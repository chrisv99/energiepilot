"""Uurwaarden overnemen uit de langetermijnstatistieken van Home Assistant."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.components.recorder.util import session_scope
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from sqlalchemy import func, select

from .const import NET_IN, PAUZE, ZON
from .kern.historie import Reeks, reken, stilgevallen

if TYPE_CHECKING:
    from .meetdienst import Meetdienst

_LOGGER = logging.getLogger(__name__)

ALLES = "alles"
WACHT_S = 10
BEGIN = datetime(2000, 1, 1, tzinfo=dt_util.UTC)


def lees(
    hass: HomeAssistant, eid: str, van: datetime, tot: datetime, periode: str
) -> Reeks:
    """(eindtijd, stand in kWh) per periode; hoort in de executor van de recorder."""
    rijen = statistics_during_period(
        hass, van, tot, {eid}, periode, {"energy": "kWh"}, {"state"}
    )
    return [
        (r["end"], r["state"]) for r in rijen.get(eid, []) if r.get("state") is not None
    ]


async def async_begin(hass: HomeAssistant, eids: list[str]) -> dict[str, date]:
    """Vanaf welke dag Home Assistant uurwaarden van deze sensoren heeft."""

    def zoek() -> dict[str, date]:
        with session_scope(hass=hass, read_only=True) as sessie:
            rijen = sessie.execute(
                select(StatisticsMeta.statistic_id, func.min(Statistics.start_ts))
                .join(Statistics, Statistics.metadata_id == StatisticsMeta.id)
                .where(StatisticsMeta.statistic_id.in_(eids))
                .group_by(StatisticsMeta.statistic_id)
            ).all()
        return {
            eid: dt_util.as_local(dt_util.utc_from_timestamp(ts)).date()
            for eid, ts in rijen
        }

    return await get_instance(hass).async_add_executor_job(zoek)


async def _na_backup(hass: HomeAssistant) -> None:
    while hass.data.get(PAUZE):
        await asyncio.sleep(WACHT_S)


async def async_neem_over(
    hass: HomeAssistant, dienst: Meetdienst, vanaf: str | None
) -> None:
    """Neem voor elke meter over wat nog niet is overgenomen.

    `vanaf` is een datum, of None voor alles wat er is. Is het al gebeurd met
    dezelfde datum, dan gebeurt er niets. Een latere datum haalt niets weg.
    """
    keuze = vanaf or ALLES
    db = dienst.db
    await _na_backup(hass)
    # De eerste eigen meting moet op schijf staan: daar sluit de historie op aan.
    await dienst.async_schrijf()
    stand = await hass.async_add_executor_job(
        lambda: {m.id: db.historie(m.id) for m in dienst.meters}
    )
    nodig = [
        m
        for m in dienst.meters
        if stand[m.id].get("vanaf") != keuze and "naad" in stand[m.id]
    ]
    if not nodig:
        return
    van = BEGIN
    if vanaf and (dag := dt_util.parse_date(vanaf)):
        # Een uur eerder: de stand aan het begin van de dag is het beginpunt.
        van = dt_util.start_of_local_day(dag) - timedelta(hours=1)
    tot = dt_util.utcnow()
    reeksen: dict[int, Reeks] = {}
    for m in dienst.meters:
        # Ook de meters die al klaar zijn: samen laten ze zien wanneer Home
        # Assistant uit stond.
        reeksen[m.id] = await get_instance(hass).async_add_executor_job(
            lees, hass, m.entiteit, van, tot, "hour"
        )

    def bereken() -> dict[int, tuple[Any, dict[str, Any]]]:
        net = [r for m in dienst.meters if m.rol == NET_IN for r in reeksen[m.id]]
        stil = stilgevallen(reeksen.values(), sorted(net))
        uit = {}
        for m in nodig:
            v = stand[m.id]
            h = reken(
                [r for r in reeksen[m.id] if r[0] >= v.get("ondergrens", 0)],
                tuple(v["naad"]),
                m.max_kw,
                stil=stil,
                gewicht=dienst.licht if m.rol == ZON else None,
                met_naad=not v.get("naad_gedaan"),
            )
            uit[m.id] = (
                h,
                {
                    **v,
                    "vanaf": keuze,
                    "naad_gedaan": v.get("naad_gedaan", False) or h is not None,
                },
            )
        return uit

    for id_, (h, voortgang) in (await hass.async_add_executor_job(bereken)).items():
        await _na_backup(hass)
        await dienst.async_zet_historie(id_, h, voortgang)
    _LOGGER.info("Historie overgenomen voor %s meters", len(nodig))

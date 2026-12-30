"""Stadsverwarming overnemen uit statistieken van een andere integratie.

Bijvoorbeeld ha-eneco: die zet de warmte per uur in Home Assistant, met de
kosten van Eneco in twee losse statistieken ernaast.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    async_list_statistic_ids,
    statistics_during_period,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .opslag import Database, WarmteUur

BEGIN = datetime(2000, 1, 1, tzinfo=dt_util.UTC)
# Zo ver terug kan de leverancier uren nog aanvullen of verbeteren.
HERZIEN = timedelta(days=7)
EENHEDEN = ("GJ", "MJ")


async def async_bronnen(hass: HomeAssistant) -> list[dict[str, str]]:
    """Alle tellers in GJ, die van Eneco eerst."""
    rijen = await async_list_statistic_ids(hass, None, "sum")
    uit = []
    for r in rijen:
        if r["statistics_unit_of_measurement"] not in EENHEDEN:
            continue
        id_ = r["statistic_id"]
        staat = hass.states.get(id_)
        uit.append({"id": id_, "naam": r["name"] or (staat.name if staat else id_)})
    return sorted(uit, key=lambda b: (not b["id"].startswith("eneco"), b["naam"]))


def _lees(hass: HomeAssistant, bron: str, van: datetime) -> list[WarmteUur]:
    """(begin, GJ, verbruikskosten, vaste kosten); in de executor van de recorder."""
    ids = [bron]
    if bron.startswith("eneco:"):
        ids += [f"{bron}_cost", f"{bron}_fixed_cost"]
    rijen = statistics_during_period(
        hass, van, None, set(ids), "hour", {"energy": "GJ"}, {"change"}
    )
    per_id = [
        {
            int(r["start"]): round(r["change"], 6)
            for r in rijen.get(i, [])
            if r.get("change") is not None
        }
        for i in ids
    ]
    kosten, vast = per_id[1:] or ({}, {})
    return [(ts, gj, kosten.get(ts), vast.get(ts)) for ts, gj in per_id[0].items()]


async def async_haal(hass: HomeAssistant, db: Database, alles: bool = False) -> None:
    """Neem nieuwe en verbeterde uren over, of met `alles` de hele historie."""
    k = await hass.async_add_executor_job(db.warmtebron)
    if not k["bron"]:
        return
    van = BEGIN
    if k["laatste"] and not alles:
        van = dt_util.utc_from_timestamp(k["laatste"]) - HERZIEN
    uren = await get_instance(hass).async_add_executor_job(_lees, hass, k["bron"], van)
    await hass.async_add_executor_job(db.zet_warmte_uren, k["bron"], uren)

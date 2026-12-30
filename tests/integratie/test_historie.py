"""Uurwaarden overnemen via de echte recorder."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import (
    Statistics,
    StatisticsMeta,
    StatisticsShortTerm,
)
from homeassistant.components.recorder.util import session_scope
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from sqlalchemy import select

from custom_components.energiepilot import backup
from custom_components.energiepilot.const import PAUZE
from tests.integratie.conftest import CONF, T0

UREN = 30 * 24


async def vul(hass, per_uur) -> None:
    """30 dagen uurwaarden en de laatste 2 uur per 5 minuten."""
    nu = T0.timestamp()

    def schrijf() -> None:
        with session_scope(hass=hass) as s:
            for naam, (eind, kw, f, eenheid) in per_uur.items():
                meta = StatisticsMeta(
                    statistic_id=f"sensor.{naam}",
                    source="recorder",
                    unit_of_measurement=eenheid,
                    unit_class="energy",
                    has_sum=True,
                    mean_type=0,
                )
                s.add(meta)
                s.flush()
                for tabel, stap, n in (
                    (Statistics, 3600, UREN),
                    (StatisticsShortTerm, 300, 24),
                ):
                    s.add_all(
                        tabel(
                            metadata_id=meta.id,
                            created_ts=0,
                            start_ts=nu - (i + 1) * stap,
                            state=(eind - kw * i * stap / 3600) * f,
                            sum=0,
                        )
                        for i in range(n)
                    )

    await get_instance(hass).async_add_executor_job(schrijf)


STANDAARD = {
    "net_in": (1000.0, 0.5, 1, "kWh"),
    "net_uit": (500.0, 0.1, 1, "kWh"),
    "zon": (8000.0, 0.2, 1000, "Wh"),
}


async def som(huis) -> dict[str, float]:
    uit: dict[str, float] = {}
    rijen = await huis.hass.async_add_executor_job(huis.dienst.db.verbruik, 0, 2**40)
    for r in rijen:
        uit[r["rol"]] = uit.get(r["rol"], 0) + r["hoeveelheid"]
    return uit


async def test_overnemen_en_opnieuw(hass, huis) -> None:
    await vul(hass, STANDAARD)
    await huis.start()
    verwacht = {k: v[1] * (UREN - 1) for k, v in STANDAARD.items()}
    assert await som(huis) == pytest.approx(verwacht)
    rijen = await huis.verbruik()
    # Uren en kwartieren overlappen niet en laten geen gat.
    net = sorted(
        (r["start"], r["duur"]) for (rol, _), r in rijen.items() if rol == "net_in"
    )
    assert all(a + d == b for (a, d), (b, _) in zip(net, net[1:], strict=False))
    assert {d for _, d in net} == {900, 3600}

    await hass.config_entries.async_reload(huis.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await som(huis) == pytest.approx(verwacht)

    # Een andere datum: opnieuw gerekend, niets dubbel en niets weg.
    dag = (T0 - timedelta(days=10)).date().isoformat()
    hass.config_entries.async_update_entry(
        huis.entry, data={**huis.entry.data, "historie_vanaf": dag}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await som(huis) == pytest.approx(verwacht)

    st = hass.states.get("sensor.energiepilot_data_since")
    assert st.state == (T0 - timedelta(days=30)).date().isoformat()
    await huis.loop(15, net_in=2)
    assert (await som(huis))["net_in"] == pytest.approx(
        verwacht["net_in"] + 0.5, abs=0.002
    )


async def test_vanaf_datum(hass, huis) -> None:
    await vul(hass, STANDAARD)
    dag = (T0 - timedelta(days=5)).date()
    with patch.dict(CONF, {"historie_vanaf": dag.isoformat()}):
        await huis.start()
    assert hass.states.get("sensor.energiepilot_data_since").state == dag.isoformat()


async def test_wacht_op_backup(hass, huis) -> None:
    """Tijdens een back-up wordt er niet geschreven, daarna alsnog."""
    await vul(hass, STANDAARD)
    hass.data[PAUZE] = True
    with patch("custom_components.energiepilot.historie.WACHT_S", 0):
        huis.entry = MockConfigEntry(domain="energiepilot", data=CONF)
        huis.entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(huis.entry.entry_id)
        await hass.async_block_till_done()
        assert await som(huis) == {}
        await backup.async_post_backup(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert (await som(huis))["zon"] == pytest.approx(0.2 * (UREN - 1))


async def test_actie(hass, huis) -> None:
    await vul(hass, STANDAARD)
    await huis.start()

    async def haal(**d):
        return (
            await hass.services.async_call(
                "energiepilot", "haal_op", d, blocking=True, return_response=True
            )
        )["verbruik"]

    v = await haal(van="2027-01-01", tot="2027-01-10", per="maand")
    assert v["2027-01"]["Van het net"]["kwh"] == pytest.approx(120)
    assert v["2027-01"]["Zon"] == {"kwh": pytest.approx(48), "geschat": 0}
    v = await haal(van="2027-01-10", tot="2027-01-10", per="uur")
    assert len(v) == 24
    with pytest.raises(ServiceValidationError):
        await haal(van="2027-01-10", tot="2027-01-09")


@pytest.mark.parametrize("gevuld", [24, 12])
async def test_teller_achteraf_gevuld(hass, huis, gevuld) -> None:
    """Een apparaatteller op 0 krijgt later alsnog historie in Home Assistant."""
    await vul(hass, {**STANDAARD, "was": (0.0, 0, 1, "kWh")})
    await huis.start()
    huis.zet("was", 0)
    sub = hass.config_entries.subentries
    r = await sub.async_init(
        (huis.entry.entry_id, "apparaat"), context={"source": "user"}
    )
    await sub.async_configure(
        r["flow_id"], {"naam": "Was", "entiteit": "sensor.was", "max_apparaat": 5}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    voor = await som(huis)
    assert voor["apparaat"] == 0

    nu = T0.timestamp()

    def stand(ts) -> float:
        return round(max(0.0, (gevuld - (nu - ts) / 300) * 0.1), 3)

    def schrijf() -> None:
        with session_scope(hass=hass) as s:
            meta = s.execute(
                select(StatisticsMeta.id).where(
                    StatisticsMeta.statistic_id == "sensor.was"
                )
            ).scalar_one()
            for tabel, stap in ((Statistics, 3600), (StatisticsShortTerm, 300)):
                for rij in s.query(tabel).filter(tabel.metadata_id == meta):
                    rij.state = stand(rij.start_ts + stap)

    await get_instance(hass).async_add_executor_job(schrijf)
    huis.zet("was", stand(nu))
    dienst = huis.dienst
    await huis.loop(9)
    assert huis.dienst is not dienst  # opnieuw geladen
    na = await som(huis)
    assert na["apparaat"] == pytest.approx(gevuld * 0.1)
    assert na["net_in"] == pytest.approx(voor["net_in"])
    rijen = await huis.verbruik()
    assert rijen["apparaat", -1]["hoeveelheid"] == pytest.approx(0.3)
    assert not await huis.dienst.async_historie_veranderd()


async def test_opnieuw_toegevoegd_na_vullen(hass, huis) -> None:
    """Weggehaald, teller gevuld, opnieuw toegevoegd: de oude nullen gaan weg."""
    await vul(hass, {**STANDAARD, "was": (0.0, 0, 1, "kWh")})
    await huis.start()
    huis.zet("was", 0)
    sub = hass.config_entries.subentries

    async def voeg_toe() -> None:
        r = await sub.async_init(
            (huis.entry.entry_id, "apparaat"), context={"source": "user"}
        )
        await sub.async_configure(
            r["flow_id"],
            {"naam": "Was", "entiteit": "sensor.was", "max_apparaat": 5},
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    await voeg_toe()
    await huis.loop(3)
    (sid,) = huis.entry.subentries
    hass.config_entries.async_remove_subentry(huis.entry, sid)
    await hass.async_block_till_done(wait_background_tasks=True)

    nu = T0.timestamp()

    def schrijf() -> None:
        with session_scope(hass=hass) as s:
            meta = s.execute(
                select(StatisticsMeta.id).where(
                    StatisticsMeta.statistic_id == "sensor.was"
                )
            ).scalar_one()
            for tabel, stap in ((Statistics, 3600), (StatisticsShortTerm, 300)):
                for rij in s.query(tabel).filter(tabel.metadata_id == meta):
                    na = (rij.start_ts + stap - (nu - 5400)) / 300
                    rij.state = round(min(1.0, max(0.0, na * 0.1)), 3)

    await get_instance(hass).async_add_executor_job(schrijf)
    huis.zet("was", 1.0)
    # Zoals de vorige versie het deed: zonder te zien dat er iets veranderd is.
    with patch.object(type(huis.dienst), "_herzien", return_value=None):
        await voeg_toe()
        assert (await som(huis))["apparaat"] == 0
        await huis.loop(20)
    await hass.config_entries.async_reload(huis.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (await som(huis))["apparaat"] == pytest.approx(1.0)
    rijen = await huis.verbruik()
    assert {
        k: r["hoeveelheid"]
        for (rol, k), r in rijen.items()
        if rol == "apparaat" and r["hoeveelheid"]
    } == pytest.approx({-6: 0.3, -5: 0.3, -4: 0.3, -3: 0.1})
    assert not await huis.dienst.async_historie_veranderd()

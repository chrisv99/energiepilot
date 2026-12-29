"""Meten in Home Assistant: kwartieren, herstart, back-up en meldingen."""

from datetime import timedelta
import sqlite3
from unittest.mock import patch

from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.energiepilot import backup
from tests.integratie.conftest import T0


async def test_kwartieren(hass, huis) -> None:
    await huis.start()
    await huis.loop(45, net_in=1.2, zon=2)
    v = await huis.verbruik()
    for k in range(3):
        assert v["net_in", k]["hoeveelheid"] == pytest.approx(0.3, abs=0.001)
        assert v["zon", k]["hoeveelheid"] == pytest.approx(0.5, abs=0.002)
        assert v["net_uit", k]["hoeveelheid"] == 0
        assert v["net_in", k]["kwaliteit"] == "gemeten"
    e = "sensor.energiepilot_last_saved"
    assert hass.states.get(e).state not in ("unknown", "unavailable")


@pytest.mark.parametrize("voor", [14, 15, 16])
async def test_herstart_rond_kwartierwissel(hass, huis, voor) -> None:
    await huis.start()
    await huis.loop(voor, net_in=4)
    await hass.config_entries.async_unload(huis.entry.entry_id)
    for _ in range(4):
        huis.stand["net_in"] += 4 / 60
        huis.nu += timedelta(minutes=1)
    huis.freezer.move_to(huis.nu)
    hass.states.async_set("sensor.net_in", "unavailable")
    await hass.config_entries.async_setup(huis.entry.entry_id)
    await huis.tik()
    huis.stand["net_in"] += 4 / 60
    await huis.loop(30 - voor - 5, net_in=4)
    v = await huis.verbruik()
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(1, abs=0.01)
    assert v["net_in", 1]["hoeveelheid"] == pytest.approx(1, abs=0.01)


async def test_backup(hass, huis) -> None:
    await huis.start()
    await huis.loop(10, net_in=6)
    await backup.async_pre_backup(hass)
    voor = huis.dienst.db.pad.read_bytes()
    await huis.loop(10, net_in=6)
    assert huis.dienst.db.pad.read_bytes() == voor
    kopie = huis.dienst.db.map / "los.db"
    kopie.write_bytes(voor)
    db = sqlite3.connect(kopie)
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert db.execute("SELECT sum(hoeveelheid) FROM verbruik").fetchone()[
        0
    ] == pytest.approx(1, abs=0.002)
    db.close()
    await backup.async_post_backup(hass)
    v = await huis.verbruik()
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(1.5, abs=0.002)
    assert v["net_in", 1]["hoeveelheid"] == pytest.approx(0.5, abs=0.002)


async def test_backup_gaat_door_bij_fout(hass, huis) -> None:
    await huis.start()
    with patch.object(huis.dienst, "async_pauzeer", side_effect=OSError):
        await backup.async_pre_backup(hass)
    await backup.async_post_backup(hass)


async def test_schijf_vol(hass, huis) -> None:
    await huis.start()
    reg = ir.async_get(hass)
    fout = sqlite3.OperationalError("database or disk is full")
    with patch.object(huis.dienst.db, "schrijf", side_effect=fout):
        await huis.loop(20, net_in=6)
        assert reg.async_get_issue("energiepilot", "schrijffout")
    await huis.loop(1, net_in=6)
    assert not reg.async_get_issue("energiepilot", "schrijffout")
    v = await huis.verbruik()
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(1.5, abs=0.002)


async def test_zon_staat_stil(hass, huis) -> None:
    """De teller hangt terwijl er wel teruggeleverd wordt, en haalt later in."""
    await huis.start()
    await huis.loop(15, zon=3, net_uit=3)
    await huis.loop(60, net_uit=3)
    reg = ir.async_get(hass)
    assert reg.async_get_issue("energiepilot", "zon_stil")
    huis.stand["zon"] += 3
    await huis.loop(30, zon=3, net_uit=3)
    assert not reg.async_get_issue("energiepilot", "zon_stil")
    v = await huis.verbruik()
    assert sum(r["hoeveelheid"] for (rol, _), r in v.items() if rol == "zon") == (
        pytest.approx(5.25, abs=0.01)
    )
    assert v["zon", 3]["hoeveelheid"] == pytest.approx(0.75, abs=0.1)
    assert v["zon", 3]["kwaliteit"] == "geschat"
    st = hass.states.get("sensor.energiepilot_anomalies")
    assert st.state == "1"
    assert st.attributes["laatste"][0]["reden"] == "inhaal"


async def test_geen_waarde(hass, huis) -> None:
    await huis.start()
    m = huis.dienst.meters[0]
    m.laatst_goed -= 7 * 3600
    hass.states.async_set("sensor.net_in", "unavailable")
    await huis.tik()
    reg = ir.async_get(hass)
    assert reg.async_get_issue("energiepilot", f"geen_waarde_{m.id}")
    await huis.loop(1)
    assert not reg.async_get_issue("energiepilot", f"geen_waarde_{m.id}")


async def test_overnemen(hass, huis) -> None:
    """Vijfminutenwaarden, met een half uur waarin Home Assistant uit stond."""
    t0 = T0.timestamp()
    net, zon = [], []
    stand = 990.0
    for i in range(-24, 1):  # van twee uur geleden tot nu
        uit = -12 <= i < -6
        if not uit:
            stand = 1000 + i / 12 * 2
        net.append({"end": t0 + i * 300, "state": stand})
        zon.append({"end": t0 + i * 300, "state": 8000.0})
    naam = "custom_components.energiepilot.historie.statistics_during_period"
    rijen = {"sensor.net_in": net, "sensor.zon": zon}

    def geef(_h, _v, _t, _e, periode, *_):
        return rijen if periode == "5minute" else {}

    with patch(naam, side_effect=geef):
        await huis.start()
        v = await huis.verbruik()
        # Nog eens starten geeft niets dubbel.
        await hass.config_entries.async_reload(huis.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert await huis.verbruik() == v
    for k in range(-8, 0):
        assert v["net_in", k]["hoeveelheid"] == pytest.approx(0.5, abs=0.002)
    assert v["net_in", -7]["kwaliteit"] == "overgenomen"
    assert v["net_in", -4]["kwaliteit"] == "geschat"
    await huis.loop(15, net_in=2)
    v = await huis.verbruik()
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(0.5, abs=0.002)


async def test_echte_statistieken(hass, huis) -> None:
    """Lezen uit de echte recorder werkt."""
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.db_schema import (
        StatisticsMeta,
        StatisticsShortTerm,
    )
    from homeassistant.components.recorder.util import session_scope

    def vul() -> None:
        with session_scope(hass=hass) as s:
            meta = StatisticsMeta(
                statistic_id="sensor.zon",
                source="recorder",
                unit_of_measurement="Wh",
                unit_class="energy",
                has_sum=True,
                mean_type=0,
            )
            s.add(meta)
            s.flush()
            for i in range(-12, 0):
                s.add(
                    StatisticsShortTerm(
                        metadata_id=meta.id,
                        created_ts=0,
                        start_ts=T0.timestamp() + i * 300,
                        state=8_000_000 + (i + 1) * 100,
                        sum=0,
                    )
                )

    await get_instance(hass).async_add_executor_job(vul)
    await huis.start()
    v = await huis.verbruik()
    assert v["zon", -1]["hoeveelheid"] == pytest.approx(0.3, abs=0.002)


async def test_hernoemen(hass, huis) -> None:
    reg = er.async_get(hass)
    hass.states.async_remove("sensor.net_in")
    reg.async_get_or_create("sensor", "p1", "1", suggested_object_id="net_in")
    huis.zet_alles()
    await huis.start()
    await huis.loop(5, net_in=6)
    hass.states.async_remove("sensor.net_in")
    reg.async_update_entity("sensor.net_in", new_entity_id="sensor.p1_nieuw")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert huis.entry.data["net_in"] == ["sensor.p1_nieuw"]
    for _ in range(10):
        huis.stand["net_in"] += 0.1
        huis.zet("p1_nieuw", huis.stand["net_in"])
        await huis.tik()
    v = await huis.verbruik()
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(1.5, abs=0.002)


async def test_prijzen(hass, huis) -> None:
    uur = timedelta(minutes=15)
    huis.zet(
        "prijs",
        0.1,
        "EUR/kWh",
        raw_today=[{"start": T0, "end": T0 + uur, "value": 0.12}],
        raw_tomorrow=[],
        tomorrow_valid=False,
    )
    await huis.start()
    huis.dienst.prijs = "sensor.prijs"
    await huis.loop(16)

    def lees():
        return huis.dienst.db.db.execute("SELECT * FROM marktprijs").fetchall()

    rijen = await hass.async_add_executor_job(lees)
    assert rijen == [("stroom", int(T0.timestamp()), 900, 0.12)]


async def test_onderhoud(hass, huis) -> None:
    await huis.start()
    await huis.dienst.async_onderhoud(huis.nu)
    assert [k.name for k in huis.dienst.db.kopieen()] == ["kopie-2027-01-12.db"]


async def test_stoppen_tijdens_backup(hass, huis) -> None:
    """Wat niet geschreven mocht worden, wordt na de start aangevuld."""
    await huis.start()
    await huis.loop(5, net_in=6)
    await backup.async_pre_backup(hass)
    await huis.loop(5, net_in=6)
    await hass.config_entries.async_unload(huis.entry.entry_id)
    await backup.async_post_backup(hass)
    await hass.config_entries.async_setup(huis.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await huis.loop(5, net_in=6)
    v = await huis.verbruik()
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(1.5, abs=0.002)


async def test_teller_loopt_over_met_herstart(hass, huis) -> None:
    """De sprong van de Envoy, met een herstart voordat hij bevestigd is."""
    await huis.start()
    await huis.loop(20, zon=3, net_uit=3)
    huis.stand["zon"] -= 2**32 / 3_600_000
    await huis.loop(5, zon=3, net_uit=3)
    await hass.config_entries.async_reload(huis.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await huis.loop(35, zon=3, net_uit=3)
    v = await huis.verbruik()
    for k in range(4):
        assert v["zon", k]["hoeveelheid"] == pytest.approx(0.75, abs=0.06)
    assert sum(v["zon", k]["hoeveelheid"] for k in range(4)) == (
        pytest.approx(3, abs=0.01)
    )
    assert huis.dienst.afwijkingen[0]["reden"] == "overloop"

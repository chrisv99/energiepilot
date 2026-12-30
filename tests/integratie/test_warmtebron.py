"""Stadsverwarming koppelen aan statistieken zoals ha-eneco ze maakt."""

from datetime import timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import async_add_external_statistics
import pytest

from custom_components.energiepilot.thermostaat import async_volg
from custom_components.energiepilot.warmtebron import async_haal
from tests.integratie.conftest import T0

BRON = "eneco:heat_1_2"
UREN = 24 * 60


def zet(hass, uren) -> None:
    """uren: {uur ten opzichte van T0: GJ}, met kosten van 40 euro per GJ."""
    for id_, eenheid, klasse, waarde in (
        (BRON, "GJ", "energy", lambda gj: gj),
        (f"{BRON}_cost", "EUR", None, lambda gj: gj * 40),
        (f"{BRON}_fixed_cost", "EUR", None, lambda _gj: 0.07),
    ):
        som, rijen = 0.0, []
        for u in sorted(uren):
            som += waarde(uren[u])
            rijen.append(
                StatisticData(
                    start=T0 + timedelta(hours=u), state=waarde(uren[u]), sum=som
                )
            )
        meta = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name="Eneco heat" if id_ == BRON else id_,
            source="eneco",
            statistic_id=id_,
            unit_class=klasse,
            unit_of_measurement=eenheid,
        )
        async_add_external_statistics(hass, meta, rijen)


async def test_koppelen(huis, hass, hass_ws_client) -> None:
    uren = {-i: 0.01 for i in range(1, UREN + 1)}
    zet(hass, uren)
    await get_instance(hass).async_block_till_done()
    await huis.start()
    ws = await hass_ws_client(hass)

    async def stuur(**m):
        await ws.send_json_auto_id(m)
        return await ws.receive_json()

    bronnen = (await stuur(type="energiepilot/warmte_bronnen"))["result"]
    assert bronnen == [{"id": BRON, "naam": "Eneco heat"}]
    fout = await stuur(type="energiepilot/warmte_koppel", bron="eneco:bestaat_niet")
    assert fout["error"]["code"] == "ongeldig"

    r = (await stuur(type="energiepilot/warmte_koppel", bron=BRON))["result"]
    k = r["koppeling"]
    assert k["naam"] == "Eneco heat" and k["aantal"] == k["met_kosten"] == UREN
    assert k["gj"] == pytest.approx(UREN * 0.01)

    # Een volle dag: per uur, en het dagtotaal met de kosten van de bron.
    dag = (T0 - timedelta(days=3)).date().isoformat()
    vraag = {"type": "energiepilot/reeks", "van": dag, "tot": dag}
    r = (await stuur(**vraag, per="kwartier"))["result"]
    assert len(r["warmte_uren"]) == 24 and r["warmte"] is None
    assert r["warmte_uren"][0]["kosten"] == pytest.approx(0.4)
    assert r["warmte_dag"]["totaal"] == pytest.approx(9.6 + 24 * 0.07)
    assert r["eerste"] == (T0 - timedelta(hours=UREN)).date().isoformat()
    r = (await stuur(**vraag, per="dag"))["result"]
    assert r["warmte"][0]["bron"] and r["warmte"][0]["gj"] == pytest.approx(0.24)

    # De bron verbetert een uur en heeft een nieuw uur.
    uren |= {-5: 0.05, 0: 0.02}
    zet(hass, uren)
    await get_instance(hass).async_block_till_done()
    await async_haal(hass, huis.dienst.db)
    bewaard = {s: gj for s, gj, *_ in huis.dienst.db.warmte_uren()}
    assert bewaard[int(T0.timestamp()) - 5 * 3600] == pytest.approx(0.05)
    assert bewaard[int(T0.timestamp())] == pytest.approx(0.02)
    assert sum(bewaard.values()) == pytest.approx(UREN * 0.01 + 0.06)

    # Ontkoppelen laat staan wat er is.
    r = (await stuur(type="energiepilot/warmte_koppel", bron=None))["result"]
    assert r["koppeling"]["bron"] is None and r["koppeling"]["aantal"] == UREN + 1
    r = await stuur(type="energiepilot/warmte_koppel", bron=None, wis=True)
    assert r["result"]["koppeling"]["aantal"] == 0


async def test_elk_uur_bijgewerkt(huis, hass) -> None:
    await huis.start()
    db = huis.dienst.db
    await hass.async_add_executor_job(db.koppel_warmte, BRON, "Eneco heat")
    zet(hass, {-1: 0.5, -2: 0.25})
    await get_instance(hass).async_block_till_done()
    huis.freezer.move_to(T0 + timedelta(minutes=7))
    huis.nu = T0 + timedelta(minutes=7)
    huis.zet_alles()
    await huis.tik()
    assert db.warmtebron()["gj"] == pytest.approx(0.75)


async def test_thermostaat(huis, hass, hass_ws_client) -> None:
    await huis.start()
    db = huis.dienst.db
    zet(hass, {-i: 0.01 for i in range(1, 49)} | {0: 0.012, 1: 0.01})
    ws = await hass_ws_client(hass)

    async def stuur(**m):
        await ws.send_json_auto_id(m)
        return await ws.receive_json()

    def thermostaat(stand, actie):
        hass.states.async_set("climate.woonkamer", stand, {"hvac_action": actie})

    r = await stuur(type="energiepilot/warmte_koppel", bron=BRON)
    assert r["result"]["koppeling"]["thermostaat"] == {"entiteit": None, "naam": None}
    fout = await stuur(type="energiepilot/thermostaat", entiteit="climate.weg")
    assert fout["error"]["code"] == "ongeldig"
    dag = {"van": T0.date().isoformat(), "tot": T0.date().isoformat()}
    r = (await stuur(type="energiepilot/reeks", per="dag", **dag))["result"]
    assert r["warmte"][0]["splitsing"] is None

    thermostaat("heat", "idle")
    r = await stuur(type="energiepilot/thermostaat", entiteit="climate.woonkamer")
    assert r["result"]["koppeling"]["thermostaat"]["entiteit"] == "climate.woonkamer"

    async def om(minuten) -> None:
        huis.nu = T0 + timedelta(minutes=minuten)
        huis.freezer.move_to(huis.nu)

    await om(20)
    thermostaat("heat", "heating")
    await om(45)
    thermostaat("off", "idle")
    await om(70)
    thermostaat("unavailable", None)
    await get_instance(hass).async_block_till_done()
    await om(130)
    await async_volg(hass, db)
    uren, t0 = db.stook_uren(), int(T0.timestamp())
    assert uren[t0] == pytest.approx((3600, 1500), abs=1)
    assert uren[t0 + 3600][0] == pytest.approx(600, abs=1)

    # Een andere naam in Home Assistant loopt gewoon door; geen thermostaat ook.
    await hass.async_add_executor_job(
        db.hernoem_warmte, "climate.woonkamer", "climate.nieuw"
    )
    assert db.thermostaat()["entiteit"] == "climate.nieuw"
    db.kies_thermostaat(None)
    assert db.stook_uren() == {}
    db.kies_thermostaat("climate.nieuw", "Nieuw", 0)
    assert len(db.stook_uren()) == 2
    # Een andere thermostaat: de recente uren worden opnieuw gelezen.
    db.kies_thermostaat("climate.ander", "Ander", 0)
    assert db.stook_uren() == {}

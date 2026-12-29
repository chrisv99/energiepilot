"""De websocket van de kaart en het meegeleverde dashboard."""

import pytest

from .conftest import T0


async def test_reeks_en_dashboard(huis, hass, hass_ws_client):
    await huis.start()
    await huis.loop(30, net_in=1.2)
    ws = await hass_ws_client(hass)
    dag = T0.date().isoformat()
    vraag = {"type": "energiepilot/reeks", "van": dag, "tot": dag, "per": "uur"}
    await ws.send_json_auto_id(vraag)
    r = (await ws.receive_json())["result"]
    assert len(r["blokken"]) == 24
    assert sum(b["waarden"].get("net_in", 0) for b in r["blokken"]) > 0.4
    assert r["eerste"] == dag

    await ws.send_json_auto_id({**vraag, "tot": "2000-01-01"})
    assert (await ws.receive_json())["error"]["code"] == "periode"

    await ws.send_json_auto_id({"type": "energiepilot/dashboard"})
    d = (await ws.receive_json())["result"]
    assert (
        d["views"][0]["sections"][0]["cards"][0]["type"] == "custom:energiepilot-card"
    )


async def test_tarief_warmte_en_kosten(huis, hass, hass_ws_client):
    await huis.start()
    await huis.loop(30, net_in=1.2)
    ws = await hass_ws_client(hass)

    async def stuur(**m):
        await ws.send_json_auto_id(m)
        return await ws.receive_json()

    dag = T0.date().isoformat()
    vast = {"vorm": "vast", "prijs": 0.5}
    t = {"soort": "stroom", "naam": "a", "van": "2026-01-01", "gegevens": vast}
    assert (await stuur(type="energiepilot/tarief_zet", tarief=t))["success"]
    nieuw = {**t, "naam": "b", "van": "2027-02-01"}
    r = (await stuur(type="energiepilot/tarief_zet", tarief=nieuw))["result"]
    assert [x["tot"] for x in r["tarieven"]] == ["2027-01-31", None]
    fout = await stuur(type="energiepilot/tarief_zet", tarief=t)
    assert fout["error"]["code"] == "ongeldig"

    vraag = {"type": "energiepilot/reeks", "van": dag, "tot": dag}
    r = (await stuur(**vraag, per="uur"))["result"]
    netto = sum(b["waarden"].get("net_in", 0) for b in r["blokken"])
    assert sum(k["inkoop"] for k in r["kosten"] if k) == pytest.approx(
        netto * 0.5, abs=1e-3
    )
    assert r["warmte"] is None and len(r["prijzen"]) == 96

    for datum, stand in (("2027-01-01", 10), ("2027-01-11", 11)):
        m = {"type": "energiepilot/warmte_zet", "sleutel": datum, "waarde": stand}
        assert (await stuur(**m))["success"]
    lager = await stuur(type="energiepilot/warmte_zet", sleutel="2027-01-12", waarde=1)
    assert lager["error"]["code"] == "ongeldig"
    r = (await stuur(**vraag, per="dag"))["result"]
    assert r["warmte"][0] is None or r["warmte"][0]["gj"] == 0

    # Een tarief met tijdblokken komt heel terug en geeft de prijs van het blok.
    blok = {"van": "00:00", "tot": "24:00", "dagen": "alle", "prijs": "0,20"}
    g = {"vorm": "blokken", "prijs": 0.9, "blokken": [blok]}
    laatste = (await stuur(type="energiepilot/beheer"))["result"]["tarieven"]
    eerste = next(x for x in laatste if x["van"] <= dag and x["soort"] == "stroom")
    r = await stuur(type="energiepilot/tarief_zet", tarief={**eerste, "gegevens": g})
    bewaard = next(x for x in r["result"]["tarieven"] if x["id"] == eerste["id"])
    assert bewaard["gegevens"]["blokken"] == [{**blok, "prijs": 0.2}]
    r = (await stuur(**vraag, per="uur"))["result"]
    assert sum(k["inkoop"] for k in r["kosten"] if k) == pytest.approx(
        netto * 0.2, abs=1e-3
    )
    kapot = {**eerste, "gegevens": {**g, "blokken": [{**blok, "van": "x"}]}}
    fout = await stuur(type="energiepilot/tarief_zet", tarief=kapot)
    assert fout["error"]["message"].startswith("Blok 1:")

    r = (await stuur(type="energiepilot/beheer"))["result"]
    for x in r["tarieven"]:
        r = (await stuur(type="energiepilot/tarief_wis", tarief_id=x["id"]))["result"]
    assert r["tarieven"] == [] and len(r["standen"]) == 2

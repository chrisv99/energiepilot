"""De websocket van de kaart en het meegeleverde dashboard."""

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

"""De instelstappen en losse apparaten."""

import json
from pathlib import Path

from homeassistant.components.energy.data import async_get_manager
from homeassistant.data_entry_flow import FlowResultType
import pytest

DOMEIN = "energiepilot"


def ingevuld(r) -> dict:
    return {
        str(k): (k.description or {}).get("suggested_value")
        for k in r["data_schema"].schema
    }


async def test_instellen(hass, huis) -> None:
    m = await async_get_manager(hass)
    m.data = {
        "energy_sources": [
            {
                "type": "grid",
                "stat_energy_from": "sensor.net_in",
                "stat_energy_to": "sensor.net_uit",
            },
            {"type": "solar", "stat_energy_from": "sensor.zon"},
            {"type": "solar", "stat_energy_from": "sensor.weg"},
        ]
    }
    c = hass.config_entries.flow
    r = await c.async_init(DOMEIN, context={"source": "user"})
    assert r["step_id"] == "net"
    assert ingevuld(r)["net_uit"] == ["sensor.net_uit"]
    r = await c.async_configure(
        r["flow_id"], {"net_in": ["sensor.zon_w"], "max_net": 25}
    )
    assert r["errors"] == {"net_in": "geen_energie"}
    r = await c.async_configure(
        r["flow_id"],
        {"net_in": ["sensor.net_in"], "net_uit": ["sensor.net_uit"], "max_net": 25},
    )
    assert r["step_id"] == "zon"
    assert ingevuld(r)["zon"] == ["sensor.zon"]
    r = await c.async_configure(r["flow_id"], {"zon": ["sensor.net_in"], "max_zon": 4})
    assert r["errors"] == {"base": "dubbel"}
    r = await c.async_configure(
        r["flow_id"],
        {"zon": ["sensor.zon"], "zon_vermogen": "sensor.zon_w", "max_zon": 4},
    )
    r = await c.async_configure(r["flow_id"], {"max_batterij": 10})
    r = await c.async_configure(r["flow_id"], {"prijs": "sensor.net_in"})
    assert r["errors"] == {"prijs": "geen_prijzen"}
    r = await c.async_configure(r["flow_id"], {})
    assert r["step_id"] == "historie"
    assert "net in: –" in r["description_placeholders"]["bereik"]
    r = await c.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["max_zon"] == 4
    huis.entry = r["result"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [x.rol for x in huis.dienst.meters] == ["net_in", "net_uit", "zon"]


async def test_apparaat_en_opnieuw_instellen(hass, huis) -> None:
    await huis.start()
    await huis.loop(5, net_in=6)
    huis.zet("airco", 50)
    sub = hass.config_entries.subentries
    r = await sub.async_init(
        (huis.entry.entry_id, "apparaat"), context={"source": "user"}
    )
    invoer = {"naam": "Airco", "entiteit": "sensor.airco", "max_apparaat": 5}
    r = await sub.async_configure(r["flow_id"], {**invoer, "entiteit": "sensor.net_in"})
    assert r["errors"] == {"entiteit": "al_gebruikt"}
    r = await sub.async_configure(r["flow_id"], invoer)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    assert huis.dienst.meters[-1].naam == "Airco"

    # Zon weghalen: wat er al stond blijft, de rest loopt door.
    c = hass.config_entries.flow
    r = await huis.entry.start_reconfigure_flow(hass)
    r = await c.async_configure(
        r["flow_id"],
        {"net_in": ["sensor.net_in"], "net_uit": ["sensor.net_uit"], "max_net": 25},
    )
    r = await c.async_configure(r["flow_id"], {"max_zon": 4})
    r = await c.async_configure(r["flow_id"], {"max_batterij": 10})
    r = await c.async_configure(r["flow_id"], {})
    r = await c.async_configure(r["flow_id"], {})
    assert r["reason"] == "reconfigure_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "zon" not in huis.entry.data
    await huis.loop(10, net_in=6)
    v = await huis.verbruik()
    assert ("zon", 0) in v
    assert v["net_in", 0]["hoeveelheid"] == pytest.approx(1.5, abs=0.002)


def test_vertalingen_gelijk() -> None:
    p = Path(__file__).parents[2] / "custom_components" / DOMEIN
    a = json.loads((p / "strings.json").read_text())
    assert a == json.loads((p / "translations" / "nl.json").read_text())


def test_engels_volledig() -> None:
    def sleutels(x, pad=""):
        if not isinstance(x, dict):
            return {pad}
        return set().union(*(sleutels(v, f"{pad}/{k}") for k, v in x.items()))

    p = Path(__file__).parents[2] / "custom_components" / DOMEIN
    nl = json.loads((p / "strings.json").read_text())
    en = json.loads((p / "translations" / "en.json").read_text())
    assert sleutels(nl) == sleutels(en)

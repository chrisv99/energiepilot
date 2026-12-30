"""De standen van binnenunits, van instellen tot rapport."""

from datetime import timedelta
from types import MappingProxyType

from homeassistant.components.recorder import get_instance
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.energiepilot.klimaat import async_volg

from .conftest import T0


async def test_airco_splitsen(huis, hass) -> None:
    await huis.start()
    huis.zet("airco", 50)
    reg = er.async_get(hass)
    unit = reg.async_get_or_create("climate", "x", "1", suggested_object_id="woon")
    assert unit.entity_id == "climate.woon"
    hass.states.async_set("climate.woon", "off")
    hass.states.async_set("climate.zolder", "off")
    units = ["climate.woon", "climate.zolder"]
    hass.config_entries.async_add_subentry(
        huis.entry,
        ConfigSubentry(
            data=MappingProxyType(
                {"entiteit": "sensor.airco", "max_apparaat": 5, "units": units}
            ),
            subentry_type="apparaat",
            title="Airco",
            unique_id=None,
        ),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    db = huis.dienst.db
    assert db.klimaat()["Airco"][0] == units

    async def om(minuten, unit=None, stand=None, **a) -> None:
        huis.nu = T0 + timedelta(minutes=minuten)
        huis.freezer.move_to(huis.nu)
        if unit:
            hass.states.async_set(unit, stand, a)
        await get_instance(hass).async_block_till_done()

    await om(15, "climate.woon", "heat")
    await om(30, "climate.woon", "fan_only")
    await om(45, "climate.zolder", "heat_cool", hvac_action="cooling")
    await om(60, "climate.zolder", "heat_cool")
    await om(75)
    await async_volg(hass, db)
    t = int(T0.timestamp())
    uit = db.klimaat_tijden(t, t + 5400)["Airco"]
    assert uit[t + 900] == pytest.approx((900, 0, 0), abs=1)
    assert uit[t + 1800] == pytest.approx((0, 0, 900), abs=1)
    assert uit[t + 2700] == pytest.approx((0, 900, 0), abs=1)
    assert t + 3600 not in uit  # automatisch, zonder te melden wat hij doet

    # Krijgt een binnenunit een andere naam, dan loopt het door.
    reg.async_update_entity("climate.woon", new_entity_id="climate.kamer")
    await hass.async_block_till_done(wait_background_tasks=True)
    db = huis.dienst.db
    assert db.klimaat()["Airco"][0] == ["climate.kamer", "climate.zolder"]
    assert t + 900 in db.klimaat_tijden(t, t + 5400)["Airco"]

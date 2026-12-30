"""Opnieuw laden terwijl de vorige start nog bezig is."""

import asyncio
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.energiepilot import historie, meetdienst, warmtebron
from tests.integratie.conftest import CONF


@pytest.mark.parametrize(
    ("module", "naam"),
    [
        (meetdienst.Meetdienst, "async_neem_over"),
        (historie, "_na_backup"),
        (warmtebron, "async_haal"),
    ],
)
async def test_herladen_tijdens_starten(huis, hass, caplog, module, naam) -> None:
    """Zoals bij snel achter elkaar apparaten toevoegen."""
    verder = asyncio.Event()
    bezig = asyncio.Event()
    echt = getattr(module, naam)

    async def traag(*a, **kw):
        if not bezig.is_set():
            bezig.set()
            await verder.wait()
        return await echt(*a, **kw)

    doel = (
        patch("custom_components.energiepilot.haal_warmte", traag)
        if module is warmtebron
        else patch.object(module, naam, traag)
    )
    huis.zet_alles()
    entry = huis.entry = MockConfigEntry(domain="energiepilot", data=CONF)
    entry.add_to_hass(hass)
    with doel:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await asyncio.wait_for(bezig.wait(), 5)
        assert await hass.config_entries.async_reload(entry.entry_id)
        verder.set()
        await hass.async_block_till_done(wait_background_tasks=True)
    fouten = [r for r in caplog.records if r.levelname == "ERROR"]
    assert not fouten, caplog.text
    # De nieuwe start meet gewoon door.
    await huis.loop(16, net_in=1.2)
    assert huis.dienst.db.verbruik(0, 2**40)

"""De database met rust laten terwijl Home Assistant een back-up maakt."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PAUZE

_LOGGER = logging.getLogger(__name__)


def _diensten(hass: HomeAssistant):
    return [
        e.runtime_data
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED
    ]


async def async_pre_backup(hass: HomeAssistant) -> None:
    for d in _diensten(hass):
        try:
            await d.async_pauzeer()
        except Exception:
            # Een fout hier zou de hele back-up van Home Assistant afbreken.
            _LOGGER.exception("Pauzeren voor de back-up is mislukt")


async def async_post_backup(hass: HomeAssistant) -> None:
    hass.data.pop(PAUZE, None)
    for d in _diensten(hass):
        try:
            await d.async_schrijf()
        except Exception:
            _LOGGER.exception("Hervatten na de back-up is mislukt")

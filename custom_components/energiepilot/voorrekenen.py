"""De jaren alvast uitrekenen, zodat ze klaarstaan als iemand ze opent."""

from __future__ import annotations

import asyncio
import logging
import sqlite3

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .kern.meten import zon_op
from .opslag import Database, Gesloten
from .rapport import klaar_te_zetten

_LOGGER = logging.getLogger(__name__)

# Even wachten: vaak volgt er nog een wijziging, en het meten gaat voor.
WACHT_S = 5
ADEM_S = 0.5


@callback
def async_reken_voor(hass: HomeAssistant, entry) -> None:
    """Begin op de achtergrond; wat er nog liep, begint opnieuw."""
    dienst = entry.runtime_data
    if dienst.voorrekenen is not None:
        dienst.voorrekenen.cancel()
    dienst.voorrekenen = entry.async_create_background_task(
        hass, _reken(hass, dienst.db), "energiepilot voorrekenen"
    )


async def _reken(hass: HomeAssistant, db: Database) -> None:
    await asyncio.sleep(WACHT_S)
    tz = dt_util.get_default_time_zone()
    zon = zon_op(hass.config.latitude, hass.config.longitude)
    try:
        werk = await hass.async_add_executor_job(
            klaar_te_zetten, db, tz, dt_util.now().date(), zon
        )
        for reken in werk:
            await hass.async_add_executor_job(reken)
            await asyncio.sleep(ADEM_S)
    except Gesloten:  # gestopt of opnieuw geladen
        return
    except sqlite3.Error, ValueError, KeyError:
        # Niet erg: bij het openen wordt het alsnog berekend.
        _LOGGER.exception("Vooraf uitrekenen is mislukt")

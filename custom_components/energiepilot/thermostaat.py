"""Bijhouden hoe lang de thermostaat per uur verwarmt.

Home Assistant bewaart dat maar enkele dagen. Energiepilot leest het daar elk
uur uit en bewaart het blijvend, zodat een herstart geen gat geeft.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.climate import (
    ATTR_HVAC_ACTION,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate import DOMAIN as CLIMATE
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .kern.tapwater import verwarmtijd
from .opslag import Database

TERUG = timedelta(days=30)
AAN = (HVACAction.HEATING, HVACAction.PREHEATING)


def is_thermostaat(hass: HomeAssistant, entiteit: str) -> bool:
    return entiteit.startswith(f"{CLIMATE}.") and hass.states.get(entiteit) is not None


def _verwarmt(s: State) -> bool | None:
    if s.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    actie = s.attributes.get(ATTR_HVAC_ACTION)
    if actie is None:
        # Zonder deze melding is alleen van 'uit' zeker dat hij niet verwarmt.
        return False if s.state == HVACMode.OFF else None
    return actie in AAN


def _lees(hass: HomeAssistant, entiteit: str, van: int, tot: int):
    """In de executor van de recorder."""
    # Ook wijzigingen binnen dezelfde stand: 'verwarmt' is een kenmerk van 'heat'.
    standen = get_significant_states(
        hass,
        dt_util.utc_from_timestamp(van),
        dt_util.utc_from_timestamp(tot),
        [entiteit],
        significant_changes_only=False,
    ).get(entiteit, [])
    return verwarmtijd(
        [(s.last_updated_timestamp, _verwarmt(s)) for s in standen], van, tot
    )


async def async_volg(hass: HomeAssistant, db: Database) -> None:
    """Bewaar de hele uren die er nog niet staan."""
    t = await hass.async_add_executor_job(db.thermostaat)
    if not t["entiteit"]:
        return
    nu = dt_util.utcnow()
    tot = int(nu.timestamp() // 3600) * 3600
    van = int((nu - TERUG).timestamp() // 3600) * 3600
    if t["laatste"] is not None:
        van = max(van, t["laatste"] + 3600)
    if van >= tot:
        return
    uren = await get_instance(hass).async_add_executor_job(
        _lees, hass, t["entiteit"], van, tot
    )
    await hass.async_add_executor_job(db.zet_stook_uren, t["entiteit"], uren)

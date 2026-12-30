"""Bijhouden of de binnenunits van een airco verwarmen of koelen.

Home Assistant bewaart dat maar enkele dagen; Energiepilot bewaart het blijvend.
"""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components.climate import ATTR_HVAC_ACTION, HVACAction, HVACMode
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .kern.klimaat import KOELEN, STANDBY, VERWARMEN, Tijden, tijden
from .kern.meten import KWARTIER_S
from .opslag import Database

TERUG = timedelta(days=30)
MODUS = {
    HVACMode.HEAT: VERWARMEN,
    HVACMode.COOL: KOELEN,
    HVACMode.DRY: KOELEN,
    HVACMode.FAN_ONLY: STANDBY,
    HVACMode.OFF: STANDBY,
}
# Op automatisch zegt de modus niets; sommige airco's melden dan wat ze doen.
ACTIE = {
    HVACAction.HEATING: VERWARMEN,
    HVACAction.PREHEATING: VERWARMEN,
    HVACAction.COOLING: KOELEN,
    HVACAction.DRYING: KOELEN,
    HVACAction.FAN: STANDBY,
    HVACAction.IDLE: STANDBY,
    HVACAction.OFF: STANDBY,
}


def _stand(s: State) -> str | None:
    if s.state in (HVACMode.AUTO, HVACMode.HEAT_COOL):
        return ACTIE.get(s.attributes.get(ATTR_HVAC_ACTION))
    return MODUS.get(s.state)


def _lees(hass: HomeAssistant, units: list[str], van: int, tot: int) -> Tijden:
    """In de executor van de recorder."""
    standen = get_significant_states(
        hass,
        # Een wissel precies op het begin zou anders wegvallen.
        dt_util.utc_from_timestamp(van - 1),
        dt_util.utc_from_timestamp(tot),
        units,
        significant_changes_only=False,
    )
    return tijden(
        [
            [(s.last_updated_timestamp, _stand(s)) for s in standen.get(u, [])]
            for u in units
        ],
        van,
        tot,
    )


async def async_volg(hass: HomeAssistant, db: Database) -> None:
    """Vul de standen aan tot nu; het laatste kwartier wordt opnieuw gelezen."""
    nu = dt_util.utcnow()
    tot = int(nu.timestamp())
    begin = int((nu - TERUG).timestamp() // KWARTIER_S) * KWARTIER_S
    for naam, (units, laatste) in (
        await hass.async_add_executor_job(db.klimaat)
    ).items():
        van = begin if laatste is None else max(begin, laatste)
        gelezen = await get_instance(hass).async_add_executor_job(
            _lees, hass, units, van, tot
        )
        await hass.async_add_executor_job(db.zet_klimaat_tijden, naam, units, gelezen)

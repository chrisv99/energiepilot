"""De actie `haal_op`: verbruik per periode, om na te kijken of te gebruiken."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import DOMAIN

VORM = {
    "jaar": "%Y",
    "maand": "%Y-%m",
    "dag": "%Y-%m-%d",
    "uur": "%Y-%m-%dT%H:00%z",
    "kwartier": "%Y-%m-%dT%H:%M%z",
}
SCHEMA = vol.Schema(
    {
        vol.Required("van"): cv.date,
        vol.Required("tot"): cv.date,
        vol.Required("per", default="dag"): vol.In(list(VORM)),
    }
)


def registreer(hass: HomeAssistant) -> None:
    async def haal_op(call: ServiceCall) -> ServiceResponse:
        van, tot = call.data["van"], call.data["tot"]
        if tot < van:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="tot_voor_van"
            )
        entries = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state is ConfigEntryState.LOADED
        ]
        if not entries:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="niet_geladen"
            )
        db = entries[0].runtime_data.db
        begin = dt_util.start_of_local_day(van)
        eind = dt_util.start_of_local_day(tot + timedelta(days=1))
        vorm, tz = VORM[call.data["per"]], dt_util.get_default_time_zone()

        def tel() -> dict:
            uit: dict[str, dict[str, dict]] = {}
            for r in db.verbruik(int(begin.timestamp()), int(eind.timestamp())):
                t = datetime.fromtimestamp(r["start"], tz).strftime(vorm)
                vak = uit.setdefault(t, {}).setdefault(
                    r["naam"], {"kwh": 0.0, "geschat": 0.0}
                )
                vak["kwh"] += r["hoeveelheid"]
                if r["kwaliteit"] == "geschat":
                    vak["geschat"] += r["hoeveelheid"]
            for vak in uit.values():
                for v in vak.values():
                    v.update({k: round(x, 3) for k, x in v.items()})
            return uit

        return {"verbruik": await hass.async_add_executor_job(tel)}

    hass.services.async_register(
        DOMAIN, "haal_op", haal_op, SCHEMA, supports_response=SupportsResponse.ONLY
    )

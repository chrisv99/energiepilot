"""De gegevens voor de kaart, en het aanmelden van kaart en dashboard."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml_dict
import voluptuous as vol

from .const import DOMAIN
from .kern.reeks import PER, TeVeel, reeks

MAP = Path(__file__).parent
DASHBOARD = MAP / "dashboard.yaml"
SCRIPT = MAP / "frontend" / "energiepilot.js"
URL = f"/{DOMAIN}/energiepilot.js"


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/reeks",
        vol.Required("van"): cv.date,
        vol.Required("tot"): cv.date,
        vol.Required("per"): vol.In(PER),
    }
)
@websocket_api.async_response
async def ws_reeks(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Geef het verbruik per staaf van een periode."""
    entries = [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED
    ]
    if not entries:
        connection.send_error(msg["id"], "niet_geladen", "Energiepilot is niet geladen")
        return
    db = entries[0].runtime_data.db
    van, tot, per = msg["van"], msg["tot"], msg["per"]
    if tot < van:
        connection.send_error(msg["id"], "periode", "tot ligt voor van")
        return
    tz = dt_util.get_default_time_zone()

    def lees() -> dict[str, Any]:
        begin = dt_util.start_of_local_day(van)
        eind = dt_util.start_of_local_day(tot + timedelta(days=1))
        rijen = db.verbruik(int(begin.timestamp()), int(eind.timestamp()))
        uit = reeks(rijen, van, tot, per, tz)
        eerste = db.eerste()
        uit["eerste"] = (
            None
            if eerste is None
            else datetime.fromtimestamp(eerste, tz).date().isoformat()
        )
        return uit

    try:
        connection.send_result(msg["id"], await hass.async_add_executor_job(lees))
    except TeVeel:
        connection.send_error(msg["id"], "periode", "De periode is te lang")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard"})
@websocket_api.async_response
async def ws_dashboard(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Geef de inhoud van het dashboard."""
    inhoud = await hass.async_add_executor_job(load_yaml_dict, str(DASHBOARD))
    connection.send_result(msg["id"], inhoud)


@callback
def async_registreer_opdrachten(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_reeks)
    websocket_api.async_register_command(hass, ws_dashboard)


async def async_registreer_script(hass: HomeAssistant) -> None:
    """Laad het script in de frontend, als die er is."""
    if "frontend" not in hass.config.components or hass.http is None:
        return
    versie = (await async_get_integration(hass, DOMAIN)).version
    await hass.http.async_register_static_paths(
        [StaticPathConfig(URL, str(SCRIPT), False)]
    )
    # De versie in het adres voorkomt dat de browser een oud script bewaart.
    add_extra_js_url(hass, f"{URL}?v={versie}")

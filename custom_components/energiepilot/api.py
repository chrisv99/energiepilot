"""De gegevens voor de kaart, en het aanmelden van kaart en dashboard."""

from __future__ import annotations

from datetime import date, datetime, timedelta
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
from .kern.kosten import Fout, controleer_tarief, controleer_warmte
from .kern.meten import zon_op
from .kern.reeks import PER, TeVeel
from .opslag import Database, Gesloten
from .rapport import jaarafrekening, rapport
from .thermostaat import (
    TERUG,
    async_volg,
    is_thermostaat,
)
from .voorrekenen import async_reken_voor
from .warmtebron import async_bronnen, async_haal

MAP = Path(__file__).parent
DASHBOARD = MAP / "dashboard.yaml"
SCRIPT = MAP / "frontend" / "energiepilot.js"
URL = f"/{DOMAIN}/energiepilot.js"


def _db(hass: HomeAssistant, connection, msg) -> Database | None:
    for e in hass.config_entries.async_entries(DOMAIN):
        if e.state is ConfigEntryState.LOADED:
            return e.runtime_data.db
    connection.send_error(msg["id"], "niet_geladen", "Energiepilot is niet geladen")
    return None


async def _antwoord(hass: HomeAssistant, connection, msg, werk) -> None:
    """Voer `werk(db)` uit buiten de event loop en stuur het resultaat."""
    if (db := _db(hass, connection, msg)) is None:
        return
    try:
        connection.send_result(msg["id"], await hass.async_add_executor_job(werk, db))
    except Gesloten:  # laadt net opnieuw
        connection.send_error(msg["id"], "niet_geladen", "Energiepilot is niet geladen")
    except TeVeel:
        connection.send_error(msg["id"], "periode", "De periode is te lang")
    except Fout as fout:
        connection.send_error(msg["id"], "ongeldig", str(fout))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/reeks",
        vol.Required("van"): cv.date,
        vol.Required("tot"): cv.date,
        vol.Required("per"): vol.In(PER),
    }
)
@websocket_api.async_response
async def ws_reeks(hass, connection, msg) -> None:
    """Geef verbruik en kosten per staaf van een periode."""
    van, tot, per = msg["van"], msg["tot"], msg["per"]
    if tot < van:
        connection.send_error(msg["id"], "periode", "tot ligt voor van")
        return
    tz = dt_util.get_default_time_zone()
    vandaag = dt_util.now().date()
    zon = zon_op(hass.config.latitude, hass.config.longitude)
    await _antwoord(
        hass, connection, msg, lambda db: rapport(db, van, tot, per, tz, vandaag, zon)
    )


def _reken_voor(hass: HomeAssistant) -> None:
    """Na een ander tarief kloppen alle eerder berekende jaren niet meer."""
    for e in hass.config_entries.async_entries(DOMAIN):
        if e.state is ConfigEntryState.LOADED:
            async_reken_voor(hass, e)


def _afrekening(hass: HomeAssistant, begin: date | None):
    tz = dt_util.get_default_time_zone()
    vandaag = dt_util.now().date()
    zon = zon_op(hass.config.latitude, hass.config.longitude)
    return lambda db: jaarafrekening(db, begin, tz, vandaag, zon)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/afrekening", vol.Optional("begin"): cv.date}
)
@websocket_api.async_response
async def ws_afrekening(hass, connection, msg) -> None:
    """De jaarafrekening van een contractjaar; zonder begin die van nu."""
    await _antwoord(hass, connection, msg, _afrekening(hass, msg.get("begin")))


_BEDRAG = vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=0, max=100000)))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/afrekening_zet",
        vol.Required("begin"): cv.date,
        vol.Required("voorschot"): _BEDRAG,
        vol.Required("bonus"): _BEDRAG,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_afrekening_zet(hass, connection, msg) -> None:
    lees = _afrekening(hass, msg["begin"])

    def werk(db: Database) -> dict:
        db.zet_afrekening(msg["begin"].isoformat(), msg["voorschot"], msg["bonus"])
        return lees(db)

    await _antwoord(hass, connection, msg, werk)


def _beheer(db: Database) -> dict[str, Any]:
    tz = dt_util.get_default_time_zone()
    standen, maanden = db.warmte()
    koppeling = db.warmtebron()
    for k in ("eerste", "laatste"):
        if koppeling[k] is not None:
            koppeling[k] = datetime.fromtimestamp(koppeling[k], tz).isoformat()
    koppeling["thermostaat"] = {
        k: v for k, v in db.thermostaat().items() if k != "laatste"
    }
    return {
        "koppeling": koppeling,
        "tarieven": db.tarieven(),
        "standen": [{"datum": d, "stand": s, "nieuw": n} for d, s, n in standen],
        "maanden": [{"maand": m, "gj": g} for m, g in maanden.items()],
        "afwijkingen": [
            {
                **a,
                "van": datetime.fromtimestamp(a["van"], tz).isoformat(),
                "tot": datetime.fromtimestamp(a["tot"], tz).isoformat(),
            }
            for a in db.afwijkingen(50)
        ],
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/beheer"})
@websocket_api.async_response
async def ws_beheer(hass, connection, msg) -> None:
    """Tarieven, meterstanden en afwijkingen."""
    await _antwoord(hass, connection, msg, _beheer)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/tarief_zet", vol.Required("tarief"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_tarief_zet(hass, connection, msg) -> None:
    def werk(db: Database) -> dict:
        alle = db.tarieven()
        nieuw = dict(msg["tarief"])
        sluit = None
        # Een nieuwe periode sluit de lopende periode ervoor af.
        for a in alle:
            if (
                not nieuw.get("id")
                and a["soort"] == nieuw.get("soort")
                and not a["tot"]
                and a["van"] < str(nieuw.get("van"))
            ):
                try:
                    dag = date.fromisoformat(nieuw["van"]) - timedelta(days=1)
                except ValueError:
                    break
                sluit = (a["id"], dag.isoformat())
                a["tot"] = sluit[1]
        db.zet_tarief(controleer_tarief(nieuw, alle), sluit)
        return _beheer(db)

    await _antwoord(hass, connection, msg, werk)
    _reken_voor(hass)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/tarief_wis", vol.Required("tarief_id"): int}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_tarief_wis(hass, connection, msg) -> None:
    def werk(db: Database) -> dict:
        db.wis_tarief(msg["tarief_id"])
        return _beheer(db)

    await _antwoord(hass, connection, msg, werk)
    _reken_voor(hass)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/warmte_zet",
        vol.Required("sleutel"): str,
        vol.Required("waarde"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("nieuw", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_warmte_zet(hass, connection, msg) -> None:
    sleutel, waarde, nieuw = msg["sleutel"], msg["waarde"], msg["nieuw"]

    def werk(db: Database) -> dict:
        controleer_warmte(db.warmte()[0], sleutel, waarde, nieuw)
        db.zet_warmte(sleutel, waarde, nieuw)
        return _beheer(db)

    await _antwoord(hass, connection, msg, werk)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/warmte_bronnen"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_warmte_bronnen(hass, connection, msg) -> None:
    """Statistieken in GJ waaraan de stadsverwarming te koppelen is."""
    connection.send_result(msg["id"], await async_bronnen(hass))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/warmte_koppel",
        vol.Required("bron"): vol.Any(None, str),
        vol.Optional("wis", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_warmte_koppel(hass, connection, msg) -> None:
    """Koppel een bron en neem meteen alles over, of stop de koppeling."""
    if (db := _db(hass, connection, msg)) is None:
        return
    bron, naam = msg["bron"], ""
    if bron:
        namen = {b["id"]: b["naam"] for b in await async_bronnen(hass)}
        if bron not in namen:
            connection.send_error(msg["id"], "ongeldig", "Deze bron bestaat niet")
            return
        naam = namen[bron]
    try:
        await hass.async_add_executor_job(db.koppel_warmte, bron, naam, msg["wis"])
        await async_haal(hass, db, alles=True)
    except Gesloten:  # laadt net opnieuw; _antwoord meldt dat
        pass
    await _antwoord(hass, connection, msg, _beheer)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/thermostaat",
        vol.Required("entiteit"): vol.Any(None, str),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_thermostaat(hass, connection, msg) -> None:
    """Kies de thermostaat voor de splitsing in verwarming en tapwater, of geen."""
    if (db := _db(hass, connection, msg)) is None:
        return
    entiteit, naam = msg["entiteit"], ""
    if entiteit:
        if not is_thermostaat(hass, entiteit):
            connection.send_error(
                msg["id"], "ongeldig", "Deze thermostaat bestaat niet"
            )
            return
        naam = hass.states.get(entiteit).name
    try:
        await hass.async_add_executor_job(
            db.kies_thermostaat,
            entiteit,
            naam,
            int((dt_util.utcnow() - TERUG).timestamp()),
        )
        await async_volg(hass, db)
    except Gesloten:  # laadt net opnieuw; _antwoord meldt dat
        pass
    await _antwoord(hass, connection, msg, _beheer)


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
    websocket_api.async_register_command(hass, ws_afrekening)
    websocket_api.async_register_command(hass, ws_afrekening_zet)
    websocket_api.async_register_command(hass, ws_beheer)
    websocket_api.async_register_command(hass, ws_tarief_zet)
    websocket_api.async_register_command(hass, ws_tarief_wis)
    websocket_api.async_register_command(hass, ws_warmte_zet)
    websocket_api.async_register_command(hass, ws_warmte_bronnen)
    websocket_api.async_register_command(hass, ws_warmte_koppel)
    websocket_api.async_register_command(hass, ws_thermostaat)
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

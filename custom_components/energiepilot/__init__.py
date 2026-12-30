"""Energiepilot: verbruik per kwartier meten en blijvend bewaren."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
import logging
from pathlib import Path
import sqlite3
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .acties import registreer
from .api import async_registreer_opdrachten, async_registreer_script
from .const import (
    APPARAAT,
    DOMAIN,
    HISTORIE_VANAF,
    LADEN,
    MAX_APPARAAT,
    MAX_VAN_ROL,
    NAAM_VAN_ROL,
    NET_IN,
    NET_UIT,
    ONTLADEN,
    PAUZE,
    PRIJS,
    STANDAARD_MAX,
    UNITS,
    ZON,
    ZON_VERMOGEN,
)
from .historie import async_neem_over as neem_historie_over
from .klimaat import async_volg as volg_klimaat
from .meetdienst import Meetdienst, Meter
from .opslag import Database, Gesloten, TeNieuw
from .thermostaat import async_volg as volg_thermostaat
from .voorrekenen import async_reken_voor
from .warmtebron import async_haal as haal_warmte

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR]
# Elke vijf minuten, en vlak na het begin van een kwartier.
KLIMAAT_MINUTEN = [m for m in range(60) if m % 5 == 0 or m % 15 == 1]

type EnergiepilotEntry = ConfigEntry[Meetdienst]


def _meters(entry: ConfigEntry) -> list[Meter]:
    d = entry.data
    meters = [
        Meter(
            rol,
            eid,
            NAAM_VAN_ROL[rol],
            d.get(MAX_VAN_ROL[rol], STANDAARD_MAX[MAX_VAN_ROL[rol]]),
            d.get(ZON_VERMOGEN) if rol == ZON else None,
        )
        for rol in (NET_IN, NET_UIT, ZON, LADEN, ONTLADEN)
        for eid in d.get(rol, [])
    ]
    meters += [
        Meter(
            APPARAAT,
            s.data["entiteit"],
            s.title,
            s.data.get(MAX_APPARAAT, STANDAARD_MAX[MAX_APPARAAT]),
        )
        for s in entry.subentries.values()
    ]
    return meters


async def async_setup(hass: HomeAssistant, _config: dict) -> bool:
    registreer(hass)
    async_registreer_opdrachten(hass)
    await async_registreer_script(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EnergiepilotEntry) -> bool:
    db = Database(Path(hass.config.path(DOMAIN)))
    dienst = Meetdienst(hass, db, _meters(entry), entry.data.get(PRIJS))
    try:
        await hass.async_add_executor_job(db.open)
        await dienst.async_laad()
        await hass.async_add_executor_job(
            db.zet_klimaat,
            {
                s.title: s.data[UNITS]
                for s in entry.subentries.values()
                if s.data.get(UNITS)
            },
        )
    except TeNieuw as fout:
        raise ConfigEntryError(
            translation_domain=DOMAIN, translation_key="te_nieuw"
        ) from fout
    except (sqlite3.Error, OSError) as fout:
        await hass.async_add_executor_job(db.sluit)
        raise ConfigEntryNotReady(f"Database niet te openen: {fout}") from fout
    if db.hersteld:
        ir.async_create_issue(
            hass,
            DOMAIN,
            "hersteld",
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="hersteld_leeg" if db.hersteld == "leeg" else "hersteld",
            translation_placeholders={"kopie": db.hersteld, "map": str(db.map)},
        )
    entry.runtime_data = dienst

    def tot_sluiting(taak: Callable[..., Awaitable[None]]):
        """Stopt Energiepilot tijdens een taak, dan houdt die stil op.

        Er gaat niets verloren: de volgende start vult aan.
        """

        async def doe(arg: Any = None) -> None:
            try:
                await taak(arg)
            except Gesloten:
                if dienst.actief:
                    raise

        return doe

    async def begin(_hass: HomeAssistant) -> None:
        await dienst.async_neem_over()
        if not dienst.actief:  # ondertussen al gestopt
            return
        # Ook als ruwe stand bewaren: daar sluit de historie op aan.
        dienst.meet(dt_util.utcnow().timestamp(), True)
        await dienst.async_schrijf()
        if not dienst.actief:
            return
        entry.async_on_unload(
            async_track_time_change(hass, tot_sluiting(dienst.async_minuut), second=0)
        )
        entry.async_on_unload(
            async_track_time_change(
                hass,
                tot_sluiting(dienst.async_onderhoud),
                hour=3,
                minute=17,
                second=30,
            )
        )

        entry.async_on_unload(
            async_track_time_change(hass, tot_sluiting(kijk_terug), minute=7, second=30)
        )
        entry.async_on_unload(
            async_track_time_change(
                hass, tot_sluiting(klimaat), minute=KLIMAAT_MINUTEN, second=10
            )
        )
        entry.async_create_background_task(
            hass, tot_sluiting(historie)(), "energiepilot historie"
        )

    async def warmte(alles: bool) -> None:
        if not dienst.actief or hass.data.get(PAUZE):
            return
        try:
            await haal_warmte(hass, db, alles)
        except Gesloten:
            raise
        except Exception:
            # Het meten gaat door; het volgende uur opnieuw.
            _LOGGER.exception("Stadsverwarming overnemen is mislukt")
        try:
            await volg_thermostaat(hass, db)
        except Gesloten:
            raise
        except Exception:
            _LOGGER.exception("Verwarmtijd van de thermostaat lezen is mislukt")

    async def klimaat(_arg: Any = None) -> None:
        if not dienst.actief or hass.data.get(PAUZE):
            return
        try:
            await volg_klimaat(hass, db)
        except Gesloten:
            raise
        except Exception:
            _LOGGER.exception("Standen van de airco lezen is mislukt")

    async def kijk_terug(nu: datetime) -> None:
        # Eén keer per dag alles, voor uren die pas veel later zijn aangevuld.
        await warmte(dt_util.as_local(nu).hour == 3)
        # Bij het opnieuw laden wordt de nieuwe historie overgenomen.
        if not hass.data.get(PAUZE) and await dienst.async_historie_veranderd():
            hass.config_entries.async_schedule_reload(entry.entry_id)

    async def historie(_arg: None) -> None:
        await warmte(True)
        await klimaat()
        try:
            await neem_historie_over(hass, dienst, entry.data.get(HISTORIE_VANAF))
        except Gesloten:
            raise
        except Exception:
            # Het meten gaat door; bij de volgende start opnieuw.
            _LOGGER.exception("Historie overnemen is mislukt")
        if dienst.actief:
            async_reken_voor(hass, entry)

    entry.async_on_unload(async_at_started(hass, tot_sluiting(begin)))

    async def afsluiten(_event: Event) -> None:
        dienst.meet(dt_util.utcnow().timestamp())
        await dienst.async_stop()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_FINAL_WRITE, afsluiten)
    )
    entry.async_on_unload(entry.add_update_listener(_herlaad))
    _volg_hernoemen(hass, entry, db)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EnergiepilotEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_stop()
    await hass.async_add_executor_job(entry.runtime_data.db.sluit)
    return True


async def _herlaad(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def _volg_hernoemen(hass: HomeAssistant, entry: ConfigEntry, db: Database) -> None:
    """Krijgt een sensor een andere naam, dan loopt zijn reeks gewoon door."""

    async def gewijzigd(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        oud = event.data.get("old_entity_id")
        nieuw = event.data["entity_id"]
        if event.data["action"] != "update" or not oud:
            return

        def om(x):
            if isinstance(x, list):
                return [om(y) for y in x]
            return nieuw if x == oud else x

        # Bron of thermostaat van de stadsverwarming staat alleen in de database.
        try:
            await hass.async_add_executor_job(db.hernoem_warmte, oud, nieuw)
        except Gesloten:
            return

        data = {k: om(v) for k, v in entry.data.items()}
        subs = [
            (s, d)
            for s in entry.subentries.values()
            if (d := {k: om(v) for k, v in s.data.items()}) != dict(s.data)
        ]
        if data == dict(entry.data) and not subs:
            return
        await hass.async_add_executor_job(db.hernoem_bron, oud, nieuw)
        for s, d in subs:
            hass.config_entries.async_update_subentry(entry, s, data=d)
        hass.config_entries.async_update_entry(entry, data=data)

    entry.async_on_unload(
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, gewijzigd)
    )

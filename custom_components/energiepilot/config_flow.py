"""Instellen: net, zon, batterij en prijzen; apparaten als eigen onderdeel."""

from __future__ import annotations

from typing import Any

from homeassistant.components.energy.data import async_get_manager
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector as sel
import voluptuous as vol

from . import bronnen, historie
from .const import (
    DOMAIN,
    HISTORIE_VANAF,
    LADEN,
    MAX_APPARAAT,
    MAX_BATTERIJ,
    MAX_NET,
    MAX_ZON,
    NET_IN,
    NET_UIT,
    ONTLADEN,
    PRIJS,
    STANDAARD_MAX,
    SUB_APPARAAT,
    UNITS,
    ZON,
    ZON_VERMOGEN,
)

METERS = (NET_IN, NET_UIT, ZON, LADEN, ONTLADEN)
VOLGORDE = {
    "net": "zon",
    "zon": "batterij",
    "batterij": "prijzen",
    "prijzen": "historie",
    "historie": None,
}

ENERGIE = sel.EntitySelectorConfig(domain="sensor", device_class="energy")
_meters = sel.EntitySelector({**ENERGIE, "multiple": True})
_meter = sel.EntitySelector(ENERGIE)
_vermogen = sel.EntitySelector(
    sel.EntitySelectorConfig(domain="sensor", device_class="power")
)
_sensor = sel.EntitySelector(sel.EntitySelectorConfig(domain="sensor"))
_kw = sel.NumberSelector(
    sel.NumberSelectorConfig(
        min=0.5,
        max=100,
        step=0.1,
        unit_of_measurement="kW",
        mode=sel.NumberSelectorMode.BOX,
    )
)

STAPPEN = {
    "net": vol.Schema(
        {
            vol.Required(NET_IN): _meters,
            vol.Optional(NET_UIT): _meters,
            vol.Required(MAX_NET, default=STANDAARD_MAX[MAX_NET]): _kw,
        }
    ),
    "zon": vol.Schema(
        {
            vol.Optional(ZON): _meters,
            vol.Optional(ZON_VERMOGEN): _vermogen,
            vol.Required(MAX_ZON, default=STANDAARD_MAX[MAX_ZON]): _kw,
        }
    ),
    "batterij": vol.Schema(
        {
            vol.Optional(LADEN): _meters,
            vol.Optional(ONTLADEN): _meters,
            vol.Required(MAX_BATTERIJ, default=STANDAARD_MAX[MAX_BATTERIJ]): _kw,
        }
    ),
    "prijzen": vol.Schema({vol.Optional(PRIJS): _sensor}),
    "historie": vol.Schema({vol.Optional(HISTORIE_VANAF): sel.DateSelector()}),
}
APPARAAT_SCHEMA = vol.Schema(
    {
        vol.Required("naam"): sel.TextSelector(),
        vol.Required("entiteit"): _meter,
        vol.Required(MAX_APPARAAT, default=STANDAARD_MAX[MAX_APPARAAT]): _kw,
        vol.Optional(UNITS): sel.EntitySelector(
            sel.EntitySelectorConfig(domain="climate", multiple=True)
        ),
    }
)


def controleer(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    fouten = {}
    for rol in METERS:
        for eid in data.get(rol, []):
            if f := bronnen.fout_meter(hass, eid):
                fouten[rol] = f
    if (e := data.get(ZON_VERMOGEN)) and (f := bronnen.fout_vermogen(hass, e)):
        fouten[ZON_VERMOGEN] = f
    if (e := data.get(PRIJS)) and (f := bronnen.fout_prijs(hass, e)):
        fouten[PRIJS] = f
    return fouten


class EnergiepilotFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUB_APPARAAT: ApparaatFlow}

    async def async_step_user(self, _invoer: Any = None) -> ConfigFlowResult:
        prefs = (await async_get_manager(self.hass)).data
        self.data = {
            rol: goed
            for rol, eids in bronnen.uit_energiedashboard(prefs).items()
            if (goed := [e for e in eids if not bronnen.fout_meter(self.hass, e)])
        }
        return await self.async_step_net()

    async def async_step_reconfigure(self, _invoer: Any = None) -> ConfigFlowResult:
        self.data = dict(self._get_reconfigure_entry().data)
        return await self.async_step_net()

    async def _stap(self, stap: str, invoer: dict[str, Any] | None) -> ConfigFlowResult:
        schema = STAPPEN[stap]
        fouten: dict[str, str] = {}
        if invoer is not None:
            fouten = controleer(self.hass, invoer)
            alles = {**self._zonder(schema), **invoer}
            gekozen = [e for r in METERS for e in alles.get(r, [])]
            if not fouten and len(gekozen) != len(set(gekozen)):
                fouten["base"] = "dubbel"
            if not fouten:
                # Een leeggemaakt veld komt niet terug in de invoer.
                self.data = alles
                if volgende := VOLGORDE[stap]:
                    return await getattr(self, f"async_step_{volgende}")()
                return self._klaar()
        return self.async_show_form(
            step_id=stap,
            data_schema=self.add_suggested_values_to_schema(
                schema, invoer if invoer is not None else self.data
            ),
            errors=fouten,
            description_placeholders=(
                {"bereik": await self._bereik()} if stap == "historie" else None
            ),
            last_step=VOLGORDE[stap] is None,
        )

    async def _bereik(self) -> str:
        """Per sensor vanaf wanneer Home Assistant uurwaarden heeft."""
        eids = [e for r in METERS for e in self.data.get(r, [])]
        begin = await historie.async_begin(self.hass, eids)
        regels = []
        for e in eids:
            st = self.hass.states.get(e)
            dag = begin[e].strftime("%d-%m-%Y") if e in begin else "–"
            regels.append(f"- {st.name if st else e}: {dag}")
        return "\n".join(regels)

    def _zonder(self, schema: vol.Schema) -> dict[str, Any]:
        velden = {str(k) for k in schema.schema}
        return {k: v for k, v in self.data.items() if k not in velden}

    def _klaar(self) -> ConfigFlowResult:
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            # De integratie herlaadt zelf als de gegevens wijzigen.
            self.hass.config_entries.async_update_entry(entry, data=self.data)
            return self.async_abort(reason="reconfigure_successful")
        return self.async_create_entry(title="Energiepilot", data=self.data)

    async def async_step_net(self, invoer: Any = None) -> ConfigFlowResult:
        return await self._stap("net", invoer)

    async def async_step_zon(self, invoer: Any = None) -> ConfigFlowResult:
        return await self._stap("zon", invoer)

    async def async_step_batterij(self, invoer: Any = None) -> ConfigFlowResult:
        return await self._stap("batterij", invoer)

    async def async_step_prijzen(self, invoer: Any = None) -> ConfigFlowResult:
        return await self._stap("prijzen", invoer)

    async def async_step_historie(self, invoer: Any = None) -> ConfigFlowResult:
        return await self._stap("historie", invoer)


class ApparaatFlow(ConfigSubentryFlow):
    """Een los apparaat met een eigen kWh-sensor."""

    async def async_step_user(self, invoer: Any = None) -> SubentryFlowResult:
        return self._toon("user", invoer, None)

    async def async_step_reconfigure(self, invoer: Any = None) -> SubentryFlowResult:
        return self._toon("reconfigure", invoer, self._get_reconfigure_subentry())

    @callback
    def _toon(self, stap: str, invoer: Any, bestaand: Any) -> SubentryFlowResult:
        entry = self._get_entry()
        fouten: dict[str, str] = {}
        if invoer is not None:
            data = dict(invoer)
            naam = data.pop("naam").strip()
            anderen = [s for s in entry.subentries.values() if s is not bestaand]
            if f := bronnen.fout_meter(self.hass, data["entiteit"]):
                fouten["entiteit"] = f
            elif any(s.data["entiteit"] == data["entiteit"] for s in anderen) or any(
                data["entiteit"] in entry.data.get(r, []) for r in METERS
            ):
                fouten["entiteit"] = "al_gebruikt"
            elif not naam or any(s.title.lower() == naam.lower() for s in anderen):
                fouten["naam"] = "naam_bezet"
            elif bestaand is not None:
                return self.async_update_and_abort(
                    entry, bestaand, title=naam, data=data
                )
            else:
                return self.async_create_entry(title=naam, data=data)
        voor = invoer
        if voor is None and bestaand is not None:
            voor = {"naam": bestaand.title, **bestaand.data}
        return self.async_show_form(
            step_id=stap,
            data_schema=self.add_suggested_values_to_schema(APPARAAT_SCHEMA, voor),
            errors=fouten,
        )

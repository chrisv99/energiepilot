"""Controlesensoren: loopt het opslaan, hoe ver terug en wat is er opgevangen."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import EnergiepilotEntry
from .const import DOMAIN
from .meetdienst import Meetdienst


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnergiepilotEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [
            LaatstOpgeslagen(entry.runtime_data),
            GegevensVanaf(entry.runtime_data),
            Afwijkingen(entry.runtime_data),
        ]
    )


class _Basis(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_info = DeviceInfo(
        identifiers={(DOMAIN, DOMAIN)},
        name="Energiepilot",
        entry_type=DeviceEntryType.SERVICE,
    )

    def __init__(self, dienst: Meetdienst) -> None:
        self.dienst = dienst
        self._attr_unique_id = f"{DOMAIN}_{self._attr_translation_key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.dienst.luister(self.async_write_ha_state))


class LaatstOpgeslagen(_Basis):
    _attr_translation_key = "laatst_opgeslagen"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        return self.dienst.laatst_opgeslagen


class GegevensVanaf(_Basis):
    _attr_translation_key = "gegevens_vanaf"
    _attr_device_class = SensorDeviceClass.DATE

    @property
    def native_value(self):
        ts = self.dienst.eerste
        if ts is None:
            return None
        return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date()


class Afwijkingen(_Basis):
    _attr_translation_key = "afwijkingen"
    _attr_state_class = SensorStateClass.TOTAL
    _unrecorded_attributes = frozenset({"laatste"})

    @property
    def native_value(self) -> int:
        return self.dienst.aantal_afwijkingen

    @property
    def extra_state_attributes(self):
        return {
            "laatste": [
                {
                    "meter": a["naam"],
                    "reden": a["reden"],
                    "van": dt_util.as_local(dt_util.utc_from_timestamp(a["van"])),
                    "tot": dt_util.as_local(dt_util.utc_from_timestamp(a["tot"])),
                    "oud": round(a["oud"], 3),
                    "nieuw": round(a["nieuw"], 3),
                    "geteld": round(a["gebruikt"], 3),
                }
                for a in self.dienst.afwijkingen
            ]
        }

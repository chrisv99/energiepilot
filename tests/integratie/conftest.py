"""Home Assistant met een P1-meter, zon en een apparaat."""

from datetime import UTC, datetime, timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

import custom_components.energiepilot

# Eerst laden: de testomgeving heeft een eigen map custom_components.
assert custom_components.energiepilot

T0 = datetime(2027, 1, 12, 11, 0, tzinfo=UTC)
CONF = {
    "net_in": ["sensor.net_in"],
    "net_uit": ["sensor.net_uit"],
    "max_net": 25,
    "zon": ["sensor.zon"],
    "zon_vermogen": "sensor.zon_w",
    "max_zon": 4,
}


@pytest.fixture(autouse=True)
def opzet(recorder_mock, enable_custom_integrations):
    return


class Huis:
    def __init__(self, hass, freezer) -> None:
        self.hass, self.freezer = hass, freezer
        self.nu = T0
        self.entry = None
        self.stand = {"net_in": 1000.0, "net_uit": 500.0, "zon": 8000.0}

    def zet(self, naam, waarde, eenheid="kWh", **a) -> None:
        a.setdefault("device_class", "power" if eenheid == "W" else "energy")
        a.setdefault("state_class", "total_increasing")
        self.hass.states.async_set(
            f"sensor.{naam}", waarde, {"unit_of_measurement": eenheid, **a}
        )

    def zet_alles(self) -> None:
        self.zet("net_in", self.stand["net_in"])
        self.zet("net_uit", self.stand["net_uit"])
        self.zet("zon", round(self.stand["zon"] * 1000), "Wh")

    async def start(self) -> None:
        self.entry = MockConfigEntry(domain="energiepilot", data=CONF)
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done(wait_background_tasks=True)

    async def loop(self, minuten, **kw) -> None:
        """Per meter een vermogen in kW."""
        for _ in range(minuten):
            for k, v in kw.items():
                self.stand[k] += v / 60
            self.zet_alles()
            await self.tik()

    async def tik(self) -> None:
        self.nu += timedelta(minutes=1)
        self.freezer.move_to(self.nu)
        async_fire_time_changed(self.hass, self.nu)
        await self.hass.async_block_till_done(wait_background_tasks=True)

    @property
    def dienst(self):
        return self.entry.runtime_data

    async def verbruik(self) -> dict[tuple[str, int], dict]:
        """(rol, kwartier na T0) → regel."""
        b = int(T0.timestamp())
        rijen = await self.hass.async_add_executor_job(
            self.dienst.db.verbruik, 0, 2**40
        )
        return {(r["rol"], (r["start"] - b) // 900): r for r in rijen}


@pytest.fixture
async def huis(hass, freezer, tmp_path, monkeypatch):
    # Alleen onze eigen map naar een tijdelijke plek.
    monkeypatch.setattr(
        "custom_components.energiepilot.Path", lambda _: tmp_path / "energiepilot"
    )
    monkeypatch.setattr("custom_components.energiepilot.voorrekenen.WACHT_S", 0)
    monkeypatch.setattr("custom_components.energiepilot.voorrekenen.ADEM_S", 0)
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(T0)
    h = Huis(hass, freezer)
    h.zet_alles()
    h.zet("zon_w", 0, "W", state_class="measurement")
    yield h
    if h.entry is not None:
        await hass.config_entries.async_unload(h.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

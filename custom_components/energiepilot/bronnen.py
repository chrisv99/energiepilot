"""Sensoren lezen. Ontbreekt iets of klopt het niet, dan None."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import (
    LADEN,
    METER_EENHEDEN,
    NET_IN,
    NET_UIT,
    ONTLADEN,
    VERMOGEN_EENHEDEN,
    ZON,
)


def _getal(waarde: Any) -> float | None:
    try:
        x = float(waarde)
    except TypeError, ValueError:
        return None
    return x if math.isfinite(x) else None


def _gelezen(hass: HomeAssistant, eid: str | None, eenheden: dict) -> float | None:
    st = hass.states.get(eid) if eid else None
    if st is None:
        return None
    k = eenheden.get(st.attributes.get("unit_of_measurement"))
    x = _getal(st.state)
    return None if k is None or x is None else x * k


def meterstand(hass: HomeAssistant, eid: str) -> float | None:
    """Meterstand in kWh."""
    return _gelezen(hass, eid, METER_EENHEDEN)


def vermogen(hass: HomeAssistant, eid: str | None) -> float | None:
    """Vermogen in W."""
    return _gelezen(hass, eid, VERMOGEN_EENHEDEN)


def fout_meter(hass: HomeAssistant, eid: str) -> str | None:
    """Foutcode als dit geen totaalteller voor energie is."""
    st = hass.states.get(eid)
    if st is None:
        return "bestaat_niet"
    if st.attributes.get("unit_of_measurement") not in METER_EENHEDEN:
        return "geen_energie"
    if st.attributes.get("state_class") not in ("total", "total_increasing"):
        return "geen_totaal"
    return None


def fout_vermogen(hass: HomeAssistant, eid: str) -> str | None:
    st = hass.states.get(eid)
    if st is None:
        return "bestaat_niet"
    if st.attributes.get("unit_of_measurement") not in VERMOGEN_EENHEDEN:
        return "geen_vermogen"
    return None


def fout_prijs(hass: HomeAssistant, eid: str) -> str | None:
    """Foutcode als dit geen kale beursprijs per kWh is."""
    st = hass.states.get(eid)
    if st is None:
        return "bestaat_niet"
    a = st.attributes
    if not isinstance(a.get("raw_today"), list):
        return "geen_prijzen"
    eenheid = str(a.get("unit_of_measurement") or a.get("unit") or "")
    if not eenheid.endswith("/kWh") or a.get("price_in_cents") is True:
        return "prijs_eenheid"
    if (_getal(a.get("additional_costs_current_hour")) or 0) != 0:
        return "prijs_niet_kaal"
    return None


def _ts(x: Any) -> float | None:
    if isinstance(x, str):
        x = dt_util.parse_datetime(x)
    return x.timestamp() if isinstance(x, datetime) else None


def marktprijzen(st: State | None) -> list[tuple[int, int, float]]:
    """(begin, duur, prijs) van vandaag en, als ze er zijn, van morgen."""
    if st is None:
        return []
    a = st.attributes
    rijen = list(a.get("raw_today") or [])
    if a.get("tomorrow_valid") is True:
        rijen += a.get("raw_tomorrow") or []
    uit = []
    for r in rijen:
        if not isinstance(r, dict):
            continue
        van, tot, w = _ts(r.get("start")), _ts(r.get("end")), _getal(r.get("value"))
        if van is not None and tot is not None and w is not None and tot > van:
            uit.append((int(van), int(tot - van), w))
    return uit


def uit_energiedashboard(prefs: dict[str, Any] | None) -> dict[str, list[str]]:
    """Sensoren die al in het Energie-dashboard staan, per rol."""
    uit: dict[str, list[str]] = {r: [] for r in (NET_IN, NET_UIT, ZON, LADEN, ONTLADEN)}

    def bij(rol: str, eid: str | None) -> None:
        # Externe statistieken (met een dubbele punt) zijn geen sensor.
        if eid and ":" not in eid and eid not in uit[rol]:
            uit[rol].append(eid)

    for b in (prefs or {}).get("energy_sources", []):
        match b.get("type"):
            case "grid":
                bij(NET_IN, b.get("stat_energy_from"))
                bij(NET_UIT, b.get("stat_energy_to"))
                for f in b.get("flow_from", []):
                    bij(NET_IN, f.get("stat_energy_from"))
                for f in b.get("flow_to", []):
                    bij(NET_UIT, f.get("stat_energy_to"))
            case "solar":
                bij(ZON, b.get("stat_energy_from"))
            case "battery":
                bij(ONTLADEN, b.get("stat_energy_from"))
                bij(LADEN, b.get("stat_energy_to"))
    return uit

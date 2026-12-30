"""Vaste waarden van Energiepilot."""

from __future__ import annotations

DOMAIN = "energiepilot"

NET_IN = "net_in"
NET_UIT = "net_uit"
ZON = "zon"
LADEN = "laden"
ONTLADEN = "ontladen"
APPARAAT = "apparaat"

ZON_VERMOGEN = "zon_vermogen"
PRIJS = "prijs"
HISTORIE_VANAF = "historie_vanaf"
MAX_NET = "max_net"
MAX_ZON = "max_zon"
MAX_BATTERIJ = "max_batterij"
MAX_APPARAAT = "max_apparaat"
UNITS = "units"

STANDAARD_MAX = {MAX_NET: 25.0, MAX_ZON: 10.0, MAX_BATTERIJ: 10.0, MAX_APPARAAT: 10.0}
MAX_VAN_ROL = {
    NET_IN: MAX_NET,
    NET_UIT: MAX_NET,
    ZON: MAX_ZON,
    LADEN: MAX_BATTERIJ,
    ONTLADEN: MAX_BATTERIJ,
    APPARAAT: MAX_APPARAAT,
}
NAAM_VAN_ROL = {
    NET_IN: "Van het net",
    NET_UIT: "Teruglevering",
    ZON: "Zon",
    LADEN: "Naar batterij",
    ONTLADEN: "Uit batterij",
}

PAUZE = "energiepilot_pauze"  # in hass.data: er loopt een back-up
SUB_APPARAAT = "apparaat"

METER_EENHEDEN = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}
VERMOGEN_EENHEDEN = {"W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}

STIL_KWH = 1.0  # zoveel gemiste opwek voordat er een melding komt
GEEN_WAARDE_S = 6 * 3600
OVERNEMEN_DAGEN = 11

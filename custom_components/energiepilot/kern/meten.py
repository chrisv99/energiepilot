"""Toenames verdelen over vaste blokken (kwartieren of uren)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
import math

from .controle import Uitkomst

KWARTIER_S = 900
UUR_S = 3600

Gewicht = Callable[[float, float], float]


@dataclass
class Blok:
    """Wat er bij een blok opgeteld moet worden."""

    kwh: float = 0.0
    gedekt_s: float = 0.0
    geschat: bool = False


def _stukken(van: float, tot: float, duur: int) -> Iterable[tuple[int, float, float]]:
    """(blokbegin, van, tot) voor elk blok dat het tijdvak raakt."""
    t = van
    while t < tot:
        b = int(t // duur) * duur
        eind = min(tot, b + duur)
        yield b, t, eind
        t = eind


def verdeel(
    uit: Uitkomst, duur: int = KWARTIER_S, gewicht: Gewicht | None = None
) -> dict[int, Blok]:
    """Verdeel naar tijd, of met `gewicht` (daglicht) als er geschat wordt.

    De som blijft altijd gelijk aan de som van de toenames.
    """
    blokken: dict[int, Blok] = {}
    for t in uit.toenames:
        stukken = list(_stukken(t.van, t.tot, duur)) or [
            (int(t.tot // duur) * duur, t.tot, t.tot)
        ]
        delen = [b - a for _, a, b in stukken]
        if t.geschat and gewicht is not None:
            licht = [gewicht(a, b) for _, a, b in stukken]
            if sum(licht) > 0:
                delen = licht
        totaal = sum(delen)
        # Binnen één blok maakt de verdeling niet uit en is het gewoon gemeten.
        # Een geschatte hoeveelheid na een sprong staat in de afwijkingen.
        geschat = t.geschat and len(stukken) > 1
        for (b, _, _), deel in zip(stukken, delen, strict=True):
            blok = blokken.setdefault(b, Blok())
            blok.kwh += t.kwh * (deel / totaal if totaal else 1 / len(delen))
            blok.geschat |= geschat and deel > 0
    for van, tot in uit.dekking:
        for b, a, e in _stukken(van, tot, duur):
            blokken.setdefault(b, Blok()).gedekt_s += e - a
    for a in uit.afwijkingen:
        if a.reden != "uitschieter" and a.gebruikt > 0:
            b = int(max(a.van, a.tot - 1) // duur) * duur
            blokken.setdefault(b, Blok()).geschat = True
    return blokken


# De zon komt op als de bovenrand zichtbaar wordt: het midden staat dan nog
# 0,833 graden onder de horizon.
OPKOMST = math.sin(math.radians(-0.833))


def zonnestand(ts: float, breedte: float, lengte: float) -> float:
    """Sinus van de zonshoogte, 0 als de zon onder is. Op een graad nauwkeurig."""
    return max(_hoogte(ts, breedte, lengte), 0.0)


def zon_op(breedte: float, lengte: float) -> Callable[[float], bool]:
    """Of een tijdstip tussen zonsopkomst en zonsondergang valt."""

    def op(ts: float) -> bool:
        return _hoogte(ts, breedte, lengte) > OPKOMST

    return op


def _hoogte(ts: float, breedte: float, lengte: float) -> float:
    d = datetime.fromtimestamp(ts, UTC)
    dag = d.timetuple().tm_yday + (d.hour + d.minute / 60) / 24
    g = 2 * math.pi * (dag - 1) / 365.25
    decl = (
        0.006918
        - 0.399912 * math.cos(g)
        + 0.070257 * math.sin(g)
        - 0.006758 * math.cos(2 * g)
        + 0.000907 * math.sin(2 * g)
    )
    tijdsvereffening = 229.18 * (
        0.000075
        + 0.001868 * math.cos(g)
        - 0.032077 * math.sin(g)
        - 0.014615 * math.cos(2 * g)
        - 0.040849 * math.sin(2 * g)
    )
    minuten = d.hour * 60 + d.minute + d.second / 60 + tijdsvereffening + 4 * lengte
    uurhoek = math.radians(minuten / 4 - 180)
    b = math.radians(breedte)
    return math.sin(b) * math.sin(decl) + math.cos(b) * math.cos(decl) * math.cos(
        uurhoek
    )


def daglicht(breedte: float, lengte: float) -> Gewicht:
    """Gewicht naar zonshoogte, voor het verdelen van zonopwek over een gat."""

    def gewicht(van: float, tot: float) -> float:
        midden = [van + (tot - van) * f for f in (1 / 6, 1 / 2, 5 / 6)]
        return sum(zonnestand(t, breedte, lengte) for t in midden) / 3 * (tot - van)

    return gewicht


def bewezen_zon(
    net_in: float, net_uit: float, geladen: float, ontladen: float
) -> float:
    """Zoveel zon moet er minstens geweest zijn: het huis levert zelf niets."""
    return max(net_uit + geladen - net_in - ontladen, 0.0)

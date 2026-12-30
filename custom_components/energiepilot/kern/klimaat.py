"""Verbruik van een airco verdelen over verwarmen, koelen en stand-by.

Dat volgt uit de standen van de binnenunits die op dezelfde meter zitten.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from .meten import KWARTIER_S

VERWARMEN, KOELEN, STANDBY, REST = DELEN = ("verwarmen", "koelen", "standby", "rest")

# Begin van het kwartier → seconden verwarmen, koelen en stand-by.
type Tijden = dict[int, tuple[float, float, float]]


def samen(standen: Iterable[str | None]) -> str | None:
    """De stand van alle binnenunits samen; None is onbekend."""
    s = set(standen)
    if {VERWARMEN, KOELEN} <= s:
        return None
    for een in (VERWARMEN, KOELEN):
        if een in s:
            return een
    return STANDBY if s == {STANDBY} else None


def tijden(
    units: Iterable[Iterable[tuple[float, str | None]]], van: int, tot: int
) -> Tijden:
    """`units` zijn per binnenunit de wisselingen op volgorde: tijd en stand."""
    units = list(units)
    wissels = [(ts, i, stand) for i, rij in enumerate(units) for ts, stand in rij]
    wissels.sort(key=lambda w: w[0])
    nu: list[str | None] = [None] * len(units)
    uit: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for n, (ts, i, stand) in enumerate(wissels):
        nu[i] = stand
        eind = wissels[n + 1][0] if n + 1 < len(wissels) else tot
        if (wat := samen(nu)) is None:
            continue
        a, b = max(ts, van), min(eind, tot)
        while a < b:
            kwartier = int(a // KWARTIER_S) * KWARTIER_S
            grens = min(b, kwartier + KWARTIER_S)
            uit[kwartier][DELEN.index(wat)] += grens - a
            a = grens
    return {k: (round(w, 1), round(c, 1), round(s, 1)) for k, (w, c, s) in uit.items()}


def aandelen(bekend: Tijden, start: int, duur: int) -> dict[str, float]:
    """Deel van het verbruik per stand, samen 1.

    Heeft de airco in dit blok verwarmd of gekoeld, dan hoort het hele blok
    daarbij: wat hij uitgeschakeld gebruikt is daarnaast te verwaarlozen. Een
    kwartier dat nog loopt telt al na een minuut; zonder standen blijft het
    ongesplitst.
    """
    warm = koel = stil = 0.0
    for k in range(start, start + duur, KWARTIER_S):
        w, c, s = bekend.get(k, (0.0, 0.0, 0.0))
        warm, koel, stil = warm + w, koel + c, stil + s
    if warm + koel + stil < duur / 20:
        return {REST: 1.0}
    if warm + koel == 0:
        return {STANDBY: 1.0}
    delen = {VERWARMEN: warm / (warm + koel), KOELEN: koel / (warm + koel)}
    return {k: v for k, v in delen.items() if v}


def deelrijen(
    rijen: Iterable[dict[str, Any]], bekend: Mapping[str, Tijden]
) -> list[dict[str, Any]]:
    """Extra rijen met rol `deel` voor de apparaten in `bekend`.

    Ze komen naast de rij van het apparaat zelf en tellen nergens dubbel mee.
    """
    uit = []
    for r in rijen:
        if r["rol"] != "apparaat" or r["naam"] not in bekend:
            continue
        for deel, x in aandelen(bekend[r["naam"]], r["start"], r["duur"]).items():
            uit.append(
                r
                | {
                    "rol": "deel",
                    "naam": f"{deel}:{r['naam']}",
                    "hoeveelheid": r["hoeveelheid"] * x,
                    "kwaliteit": "gemeten",
                }
            )
    return uit

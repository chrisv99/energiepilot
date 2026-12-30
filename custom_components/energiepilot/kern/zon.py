"""Hoeveel van de zelf gebruikte zon via de accu gaat."""

from __future__ import annotations

from typing import Any


def via_accu(w: dict[str, float]) -> float:
    """Zon die in dit blok de accu in ging.

    De zon gaat eerst naar het huis. Wat het huis niet nodig had en ook niet is
    teruggeleverd, ging de accu in; de rest van het laden kwam van het net.
    """
    zon, laden, terug = w.get("zon", 0.0), w.get("laden", 0.0), w.get("net_uit", 0.0)
    huis = w.get("net_in", 0.0) + zon + w.get("ontladen", 0.0) - terug - laden
    eigen = max(0.0, zon - terug)
    return min(laden, max(0.0, eigen - max(0.0, huis)))


def accurijen(
    blokken: dict[tuple[int, int], dict[str, float]],
) -> list[dict[str, Any]]:
    """Extra rijen met rol `zon_accu`; ze tellen nergens dubbel mee."""
    return [
        {
            "rol": "zon_accu",
            "naam": "Zon via accu",
            "start": start,
            "duur": duur,
            "hoeveelheid": kwh,
            "kwaliteit": "gemeten",
        }
        for (start, duur), w in blokken.items()
        if (kwh := via_accu(w)) > 0
    ]

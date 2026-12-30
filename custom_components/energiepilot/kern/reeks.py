"""Opgeslagen blokken samenvoegen tot de staven van een grafiek."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

PER = ("jaar", "maand", "dag", "dagdeel", "uur", "kwartier")
DAGDEEL_UUR = 6
MAX_STAVEN = 3000  # ruim een maand in kwartieren


class TeVeel(ValueError):
    """Zoveel staven tegelijk passen niet in een grafiek."""


def _ts(d: date, tz: tzinfo, uur: int = 0) -> int:
    return int(datetime.combine(d, time(uur), tz).timestamp())


def grenzen(van: date, tot: date, per: str, tz: tzinfo) -> list[int]:
    """Begintijd van elke staaf van `van` tot en met `tot`, plus het einde."""
    eind = _ts(tot + timedelta(days=1), tz)
    if per in ("uur", "kwartier"):
        stap = 3600 if per == "uur" else 900
        aantal = (eind - _ts(van, tz)) // stap
        if aantal > MAX_STAVEN:
            raise TeVeel(aantal)
        return [*range(_ts(van, tz), eind, stap), eind]
    if (tot - van).days >= MAX_STAVEN * {"jaar": 366, "maand": 31}.get(per, 1):
        raise TeVeel((tot - van).days)
    uit, d = [], van
    while d <= tot:
        if per == "dagdeel":
            uit += [_ts(d, tz, u) for u in range(0, 24, DAGDEEL_UUR)]
        elif (
            per == "dag"
            or d == van
            or (d.day == 1 and (per == "maand" or d.month == 1))
        ):
            uit.append(_ts(d, tz))
        d += timedelta(days=1)
    return [*uit, eind]


def sleutel(rol: str, naam: str) -> str:
    return f"{rol}:{naam}" if rol in ("apparaat", "deel") else rol


def reeks(
    rijen: Iterable[dict[str, Any]], van: date, tot: date, per: str, tz: tzinfo
) -> dict[str, Any]:
    """Tel de rijen per staaf op.

    `kwartieren` is onwaar als er uurwaarden tussen zitten: die zijn niet in
    kwartieren te tonen zonder ze te verzinnen.
    """
    g = grenzen(van, tot, per, tz)
    blokken = [
        {
            "van": datetime.fromtimestamp(t, UTC).isoformat(),
            "waarden": {},
            "geschat": 0.0,
        }
        for t in g[:-1]
    ]
    meters: dict[str, dict[str, str]] = {}
    kwartieren = True
    i = 0
    for r in sorted(rijen, key=lambda r: r["start"]):
        if not g[0] <= r["start"] < g[-1]:
            continue
        while r["start"] >= g[i + 1]:
            i += 1
        k = sleutel(r["rol"], r["naam"])
        meters.setdefault(k, {"sleutel": k, "rol": r["rol"], "naam": r["naam"]})
        kwartieren = kwartieren and r["duur"] < 3600
        w = blokken[i]["waarden"]
        w[k] = w.get(k, 0.0) + r["hoeveelheid"]
        if r["kwaliteit"] == "geschat":
            blokken[i]["geschat"] += r["hoeveelheid"]
    for b in blokken:
        b["waarden"] = {k: round(v, 3) for k, v in b["waarden"].items()}
        b["geschat"] = round(b["geschat"], 3)
    return {
        "blokken": blokken,
        "meters": list(meters.values()),
        "kwartieren": kwartieren,
    }

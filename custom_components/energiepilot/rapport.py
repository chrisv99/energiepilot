"""Verbruik en kosten van een periode, uit de database. Blokkeert."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from .kern import kosten
from .kern.reeks import grenzen, reeks, sleutel
from .opslag import Database


def _ts(d: date, tz: tzinfo) -> int:
    return int(datetime.combine(d, time(), tz).timestamp())


def _blokken(rijen: list[dict]) -> dict[tuple[int, int], dict[str, float]]:
    uit: dict[tuple[int, int], dict[str, float]] = {}
    for r in rijen:
        w = uit.setdefault((r["start"], r["duur"]), {})
        k = sleutel(r["rol"], r["naam"])
        w[k] = w.get(k, 0.0) + r["hoeveelheid"]
    return uit


def _saldeerdelen(
    db: Database, tarieven: list[dict], van: date, tot: date, tz: tzinfo
) -> dict[date, tuple[float, float]]:
    """Saldeerdeel met en zonder batterij, per contractjaar in de periode."""
    jaren = set()
    d = van
    while d <= tot:
        if j := kosten.contractjaar(tarieven, d):
            jaren.add(j)
        d += timedelta(days=1)
    uit = {}
    for begin, eind in jaren:
        som = [0.0, 0.0, 0.0, 0.0]
        for w in _blokken(db.verbruik(_ts(begin, tz), _ts(eind, tz))).values():
            waarden = (
                w.get("net_in", 0.0),
                w.get("net_uit", 0.0),
                *kosten.zonder_batterij(w),
            )
            som = [a + b for a, b in zip(som, waarden, strict=True)]
        uit[begin] = (kosten.saldeerdeel(*som[:2]), kosten.saldeerdeel(*som[2:]))
    return uit


def rapport(
    db: Database, van: date, tot: date, per: str, tz: tzinfo, vandaag: date
) -> dict[str, Any]:
    g = grenzen(van, tot, per, tz)
    rijen = db.verbruik(g[0], g[-1])
    uit = reeks(rijen, van, tot, per, tz)
    eerste = db.eerste()
    eerste_dag = None if eerste is None else datetime.fromtimestamp(eerste, tz).date()
    uit["eerste"] = None if eerste_dag is None else eerste_dag.isoformat()

    tarieven = db.tarieven()
    standen, maanden = db.warmte()
    warm = kosten.warmte_per_dag(standen, maanden)
    begin = min([d for d in (eerste_dag, min(warm, default=None)) if d], default=None)
    dagen = []
    if begin:
        d = max(van, begin)
        while d <= min(tot, vandaag):
            dagen.append(d)
            d += timedelta(days=1)
    markt = kosten.Markt(db.marktprijzen(g[0], g[-1]))
    uit["kosten"] = kosten.stroom(
        _blokken(rijen),
        g,
        dagen,
        tarieven,
        markt,
        _saldeerdelen(db, tarieven, van, tot, tz),
        tz,
    )
    # Bij een dag in uren of kwartieren staan de vaste kosten los van de staven.
    uit["dag_vast"] = None
    if van == tot and per not in ("maand", "dag") and dagen:
        vast, vermindering = kosten.vast_per_dag(tarieven, van)
        uit["dag_vast"] = {
            "vast": round(vast, 4),
            "vermindering": round(vermindering, 4),
        }
    # Stadsverwarming heeft geen dagwaarden: alleen bij een jaar of maand.
    uit["warmte"] = (
        kosten.warmte(warm, g, dagen, tarieven, tz) if per in ("maand", "dag") else None
    )
    uit["prijzen"] = (
        kosten.prijsblokken(g[0], g[-1], tarieven, markt, tz)
        if van == tot and tarieven
        else []
    )
    return uit

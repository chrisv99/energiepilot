"""Verbruik en kosten van een periode, uit de database. Blokkeert."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from .kern import kosten, tapwater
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


def _saldi(
    db: Database, tarieven: list[dict], van: date, tot: date, tz: tzinfo
) -> dict[date, tuple[dict[str, kosten.Saldo], dict[str, kosten.Saldo]]]:
    """Saldo met en zonder batterij, per contractjaar in de periode."""
    jaren = set()
    d = van
    while d <= tot:
        if j := kosten.contractjaar(tarieven, d):
            jaren.add(j)
        d += timedelta(days=1)
    return {
        begin: kosten.saldering(
            _blokken(db.verbruik(_ts(begin, tz), _ts(eind, tz))), tarieven, tz
        )
        for begin, eind in jaren
    }


def rapport(
    db: Database,
    van: date,
    tot: date,
    per: str,
    tz: tzinfo,
    vandaag: date,
    zon_op: Callable[[float], bool] | None = None,
) -> dict[str, Any]:
    g = grenzen(van, tot, per, tz)
    rijen = db.verbruik(g[0], g[-1])
    uit = reeks(rijen, van, tot, per, tz)
    eerste = db.eerste()
    eerste_dag = None if eerste is None else datetime.fromtimestamp(eerste, tz).date()
    uit["eerste"] = None if eerste_dag is None else eerste_dag.isoformat()

    tarieven = db.tarieven()
    standen, maanden = db.warmte()
    uren = db.warmte_uren()
    bron = kosten.warmte_van_bron(uren, tz)
    delen = tapwater.splits(((ts, gj) for ts, gj, *_ in uren), db.stook_uren(), tz)
    delen_dag = tapwater.per_dag(delen, tz)
    warm = kosten.warmte_per_dag(standen, maanden, bron)
    begin = min([d for d in (eerste_dag, min(warm, default=None)) if d], default=None)
    if bron and (eerste_dag is None or min(bron) < eerste_dag):
        uit["eerste"] = min(bron).isoformat()
    dagen = []
    if begin:
        d = max(van, begin)
        while d <= min(tot, vandaag):
            dagen.append(d)
            d += timedelta(days=1)
    markt = kosten.Markt(db.marktprijzen(g[0], g[-1]), zon_op)
    uit["kosten"] = kosten.stroom(
        _blokken(rijen),
        g,
        dagen,
        tarieven,
        markt,
        _saldi(db, tarieven, van, tot, tz),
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
    uit["warmte"] = (
        kosten.warmte(warm, g, dagen, tarieven, tz, bron, delen_dag)
        if per in ("maand", "dag")
        else None
    )
    # Een losse dag is er alleen met een gekoppelde bron; wat zelf is ingevoerd
    # heeft geen dagwaarden.
    uit["warmte_dag"], uit["warmte_uren"] = None, []
    if van == tot and (b := bron.get(van)):
        uit["warmte_dag"] = kosten.warmte(
            warm, [g[0], g[-1]], [van], tarieven, tz, bron, delen_dag
        )[0]
        # Eén regel is een dagtotaal: Eneco heeft van vroeger geen uren.
        if b.uren > 1:
            uit["warmte_uren"] = [
                {
                    "van": datetime.fromtimestamp(ts, tz).isoformat(),
                    "gj": round(gj, 4),
                    "kosten": None
                    if euro is None or b.kosten is None
                    else round(euro, 4),
                    "tapwater": round(delen[ts].tapwater, 4) if ts in delen else None,
                    "geschat": ts in delen and delen[ts].geschat,
                }
                for ts, gj, euro, _ in uren
                if g[0] <= ts < g[-1]
            ]
    uit["prijzen"] = (
        kosten.prijsblokken(g[0], g[-1], tarieven, markt, tz)
        if van == tot and tarieven
        else []
    )
    return uit

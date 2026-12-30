"""Verbruik en kosten van een periode, uit de database. Blokkeert."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta, tzinfo
from functools import partial
from typing import Any

from .kern import afrekening, klimaat, kosten, tapwater, zon
from .kern.reeks import grenzen, reeks, sleutel
from .opslag import Database


def _ts(d: date, tz: tzinfo) -> int:
    return int(datetime.combine(d, time(), tz).timestamp())


def _blokken(rijen: list[dict]) -> Blokken:
    uit: Blokken = {}
    for r in rijen:
        w = uit.setdefault((r["start"], r["duur"]), {})
        k = sleutel(r["rol"], r["naam"])
        w[k] = w.get(k, 0.0) + r["hoeveelheid"]
    return uit


type Blokken = dict[tuple[int, int], dict[str, float]]
type Saldi = dict[date, tuple[dict[str, kosten.Saldo], dict[str, kosten.Saldo]]]


def _contractjaren(
    tarieven: list[dict], van: date, tot: date
) -> list[tuple[date, date]]:
    """De contractjaren met salderen die de periode raken."""
    dagen = (van + timedelta(days=i) for i in range((tot - van).days + 1))
    return sorted({j for d in dagen if (j := kosten.contractjaar(tarieven, d))})


def _tussen(blokken: Blokken, van: int, tot: int) -> Blokken:
    return {k: w for k, w in blokken.items() if van <= k[0] < tot}


def _stroom(
    db: Database,
    tarieven: list[dict],
    van: date,
    tot: date,
    per: str,
    dagen: list[date],
    tz: tzinfo,
    zon_op: Callable[[float], bool] | None,
) -> dict[str, Any]:
    """Verbruik en kosten van stroom per staaf."""
    g = grenzen(van, tot, per, tz)
    jaren = _contractjaren(tarieven, van, tot)
    # Salderen gaat over hele contractjaren, die buiten de periode kunnen
    # steken. Eén keer lezen is genoeg voor de staven en het salderen samen.
    nieuw = [j for j in jaren if not db.is_bewaard(("saldo", j, str(tz)))]
    alles = db.verbruik(
        min([g[0], *(_ts(b, tz) for b, _ in nieuw)]),
        max([g[-1], *(_ts(e, tz) for _, e in nieuw)]),
    )
    if bekend := db.klimaat_tijden(g[0], g[-1]):
        alles += klimaat.deelrijen(
            (r for r in alles if g[0] <= r["start"] < g[-1]), bekend
        )
    blokken = _blokken(alles)
    alles += zon.accurijen(_tussen(blokken, g[0], g[-1]))

    def saldo(jaar: tuple[date, date]):
        begin, eind = _ts(jaar[0], tz), _ts(jaar[1], tz)

        def reken():
            bron = blokken if jaar in nieuw else _blokken(db.verbruik(begin, eind))
            return kosten.saldering(_tussen(bron, begin, eind), tarieven, tz)

        return db.bewaar(("saldo", jaar, str(tz)), reken, tot=eind)

    uit = reeks([r for r in alles if g[0] <= r["start"] < g[-1]], van, tot, per, tz)
    uit["kosten"] = kosten.stroom(
        _tussen(blokken, g[0], g[-1]),
        g,
        dagen,
        tarieven,
        kosten.Markt(db.marktprijzen(g[0], g[-1]), zon_op),
        {j[0]: saldo(j) for j in jaren},
        tz,
    )
    return uit


def _stroom_per_jaar(
    db: Database,
    tarieven: list[dict],
    van: date,
    tot: date,
    per: str,
    dagen: list[date],
    tz: tzinfo,
    zon_op: Callable[[float], bool] | None,
) -> dict[str, Any]:
    """Als `_stroom`, maar per kalenderjaar onthouden.

    Een jaar dat voorbij is, hoeft zo niet bij elk nieuw kwartier opnieuw.
    """
    delen = []
    for jaar in range(van.year, tot.year + 1):
        a, b = max(van, date(jaar, 1, 1)), min(tot, date(jaar, 12, 31))
        deel_dagen = [d for d in dagen if a <= d <= b]
        einden = [b + timedelta(days=1)]
        einden += [e for _, e in _contractjaren(tarieven, a, b)]
        delen.append(
            db.bewaar(
                ("stroom", a, b, per, tuple(deel_dagen[:1] + deel_dagen[-1:]), str(tz)),
                partial(_stroom, db, tarieven, a, b, per, deel_dagen, tz, zon_op),
                tot=_ts(max(einden), tz),
            )
        )
    return {
        "blokken": [x for d in delen for x in d["blokken"]],
        "meters": list({m["sleutel"]: m for d in delen for m in d["meters"]}.values()),
        "kwartieren": all(d["kwartieren"] for d in delen),
        "kosten": [x for d in delen for x in d["kosten"]],
    }


def _warmte(db: Database, tz: tzinfo) -> tuple:
    """Alles van de warmte dat niet van de gevraagde periode afhangt."""
    standen, maanden = db.warmte()
    uren = db.warmte_uren()
    bron = kosten.warmte_van_bron(uren, tz)
    delen = tapwater.splits(((ts, gj) for ts, gj, *_ in uren), db.stook_uren(), tz)
    delen_dag = tapwater.per_dag(delen, tz)
    return uren, bron, delen, delen_dag, kosten.warmte_per_dag(standen, maanden, bron)


def rapport(
    db: Database,
    van: date,
    tot: date,
    per: str,
    tz: tzinfo,
    vandaag: date,
    zon_op: Callable[[float], bool] | None = None,
) -> dict[str, Any]:
    """Zolang er niets is bijgekomen, is dezelfde vraag meteen beantwoord."""
    return db.bewaar(
        ("rapport", van, tot, per, str(tz), vandaag),
        lambda: _rapport(db, van, tot, per, tz, vandaag, zon_op),
        warmte=True,
    )


def klaar_te_zetten(
    db: Database,
    tz: tzinfo,
    vandaag: date,
    zon_op: Callable[[float], bool] | None = None,
) -> list[Callable[[], Any]]:
    """Wat er vooraf te berekenen is: elk jaar met metingen, en alle jaren samen."""
    if (eerste := db.eerste()) is None:
        return []
    begin = datetime.fromtimestamp(eerste, tz).year
    vragen = [
        (date(j, 1, 1), date(j, 12, 31), "maand")
        for j in range(vandaag.year, begin - 1, -1)
    ]
    vragen.append((date(vandaag.year - 9, 1, 1), date(vandaag.year, 12, 31), "jaar"))
    return [partial(rapport, db, *v, tz, vandaag, zon_op) for v in vragen]


def _rapport(
    db: Database,
    van: date,
    tot: date,
    per: str,
    tz: tzinfo,
    vandaag: date,
    zon_op: Callable[[float], bool] | None,
) -> dict[str, Any]:
    eerste = db.eerste()
    eerste_dag = None if eerste is None else datetime.fromtimestamp(eerste, tz).date()
    tarieven = db.tarieven()
    uren, bron, delen, delen_dag, warm = db.bewaar(
        ("warmte", str(tz)), lambda: _warmte(db, tz), tot=0, warmte=True
    )
    begin = min([d for d in (eerste_dag, min(warm, default=None)) if d], default=None)
    # Het overzicht van de jaren begint bij het eerste jaar met gegevens.
    if per == "jaar" and begin:
        van = max(van, date(min(begin.year, tot.year), 1, 1))
    g = grenzen(van, tot, per, tz)
    uit: dict[str, Any] = {}
    uit["eerste"] = None if eerste_dag is None else eerste_dag.isoformat()
    if bron and (eerste_dag is None or min(bron) < eerste_dag):
        uit["eerste"] = min(bron).isoformat()
    dagen = []
    if begin:
        d = max(van, begin)
        while d <= min(tot, vandaag):
            dagen.append(d)
            d += timedelta(days=1)
    werk = _stroom_per_jaar if per in ("jaar", "maand") else _stroom
    uit |= werk(db, tarieven, van, tot, per, dagen, tz, zon_op)
    # De grafiek van warmte en koude is op een dag altijd per uur.
    uit["deel_uren"] = []
    if van == tot and any(m["rol"] == "deel" for m in uit["meters"]):
        uur = (
            uit
            if per == "uur"
            else _stroom(db, tarieven, van, tot, "uur", dagen, tz, zon_op)
        )
        uit["deel_uren"] = [
            {
                "van": b["van"],
                "kwh": {k: v for k, v in b["waarden"].items() if k[:5] == "deel:"},
                "kosten": {
                    k: v
                    for k, v in ((c or {}).get("apparaten") or {}).items()
                    if k[:5] == "deel:"
                },
            }
            for b, c in zip(uur["blokken"], uur["kosten"], strict=True)
        ]
    # Bij een dag in uren of kwartieren staan de vaste kosten los van de staven.
    uit["dag_vast"] = None
    if van == tot and per not in ("jaar", "maand", "dag") and dagen:
        vast, vermindering = kosten.vast_per_dag(tarieven, van)
        uit["dag_vast"] = {
            "vast": round(vast, 4),
            "vermindering": round(vermindering, 4),
        }
    uit["warmte"] = (
        kosten.warmte(warm, g, dagen, tarieven, tz, bron, delen_dag)
        if per in ("jaar", "maand", "dag")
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
        kosten.prijsblokken(
            g[0],
            g[-1],
            tarieven,
            kosten.Markt(db.marktprijzen(g[0], g[-1]), zon_op),
            tz,
        )
        if van == tot and tarieven
        else []
    )
    return uit


def jaarafrekening(
    db: Database,
    begin: date | None,
    tz: tzinfo,
    vandaag: date,
    zon_op: Callable[[float], bool] | None = None,
) -> dict[str, Any]:
    """De contractjaren en de afrekening van één ervan."""
    tarieven = db.tarieven()
    eerste = db.eerste()
    eerste_dag = (
        vandaag if eerste is None else datetime.fromtimestamp(eerste, tz).date()
    )
    jaren = [
        j for j in afrekening.contractjaren(tarieven, vandaag) if j["eind"] > eerste_dag
    ]
    uit: dict[str, Any] = {
        "jaren": [
            {
                "begin": j["begin"].isoformat(),
                "tot": (j["eind"] - timedelta(days=1)).isoformat(),
                "naam": j["naam"],
            }
            for j in jaren
        ],
        "rekening": None,
    }
    if not jaren:
        return uit
    jaar = next(
        (j for j in jaren if j["begin"] == begin),
        next((j for j in jaren if j["begin"] <= vandaag < j["eind"]), jaren[-1]),
    )
    van, eind = jaar["begin"], jaar["eind"]
    # Een lopend jaar telt tot en met gisteren.
    loopt = eind > vandaag
    tot = min(eind, vandaag)
    gemeten = _blokken(db.verbruik(_ts(van, tz), _ts(tot, tz)))
    prijzen = db.marktprijzen(_ts(van, tz), _ts(tot, tz))
    voorschot, bonus = db.afrekening(van.isoformat())
    rekening = afrekening.rekening(
        gemeten,
        van,
        tot,
        tarieven,
        kosten.Markt(prijzen, zon_op),
        tz,
        bonus or 0.0,
    )

    def schrijf(d: date) -> str:
        return f"{d.day:02d}-{d.month:02d}-{d.year}"

    meldingen = []
    if gaten := rekening.pop("gaten"):
        meldingen.append(
            f"Geen tarief van {afrekening.samenvat(gaten, schrijf)}. "
            "Vul dat aan bij Tarieven; tot dan is er geen totaal."
        )
    if (kwh := rekening.pop("zonder_prijs")) > 1:
        meldingen.append(f"Voor {kwh:g} kWh is geen beursprijs bekend.")
    gemeten_dagen = {datetime.fromtimestamp(ts, tz).date() for ts, _ in gemeten}
    ontbreekt = [
        d
        for d in (van + timedelta(days=i) for i in range((tot - van).days))
        if d not in gemeten_dagen
    ]
    if ontbreekt:
        meldingen.append(
            f"Geen metingen van {afrekening.samenvat(ontbreekt, schrijf)}; "
            "dat verbruik zit er niet in."
        )
    uit["rekening"] = rekening | {
        "begin": van.isoformat(),
        "tot": (eind - timedelta(days=1)).isoformat(),
        "naam": jaar["naam"],
        "loopt": loopt,
        "gemeten_tot": (tot - timedelta(days=1)).isoformat(),
        # Het voorschot over dezelfde tijd: bij een lopend jaar de volle maanden.
        "maanden": afrekening.hele_maanden(van, vandaag)
        if loopt
        else max(1, round((eind - van).days / kosten.DAGEN_PER_MAAND)),
        "voorschot": voorschot,
        "bonus": bonus,
        "meldingen": meldingen,
        "kwh": {
            k: round(sum(w.get(k, 0.0) for w in gemeten.values()), 1)
            for k in ("net_in", "net_uit")
        },
    }
    return uit

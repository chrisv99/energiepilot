"""De jaarafrekening van stroom per contractjaar, zoals de leverancier die maakt.

Wat nog moet komen is geschat uit dezelfde dagen een of twee jaar eerder.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from . import kosten

# Korter dan dit is geen eigen afrekening; dat hoort bij het jaar ernaast.
KORT = timedelta(days=15)
# Zo ver vooruit is een contract te bekijken.
VOORUIT = timedelta(days=366)
# Weken terug, zodat een werkdag op een werkdag valt.
TERUG = (timedelta(days=364), timedelta(days=728))

Blokken = dict[tuple[int, int], dict[str, float]]


def contractjaren(tarieven: list[dict], vandaag: date) -> list[dict[str, Any]]:
    """Eerste dag, de dag erna en de naam van elke afrekening.

    Aansluitende periodes met hetzelfde begin van het contract horen bij elkaar.
    """
    ketens: list[list[dict]] = []
    for t in sorted(
        (t for t in tarieven if t["soort"] == "stroom"), key=lambda t: t["van"]
    ):
        vorige = ketens[-1][-1] if ketens else None
        if (
            vorige
            and vorige["tot"]
            and date.fromisoformat(vorige["tot"]) + timedelta(days=1)
            == date.fromisoformat(t["van"])
            and t["gegevens"].get("contractstart")
            and kosten._contractstart(t) == kosten._contractstart(ketens[-1][0])
        ):
            ketens[-1].append(t)
        else:
            ketens.append([t])

    uit = []
    for keten in ketens:
        start = kosten._contractstart(keten[0])
        eerste = date.fromisoformat(keten[0]["van"])
        if tot := keten[-1]["tot"]:
            einde = date.fromisoformat(tot) + timedelta(days=1)
        else:
            einde = kosten._op_dag(start, max(eerste, vandaag).year)
            while einde <= max(eerste, vandaag):
                einde = kosten._op_dag(start, einde.year + 1)
        grens = [eerste]
        for jaar in range(eerste.year, einde.year + 1):
            d = kosten._op_dag(start, jaar)
            if eerste < d < einde:
                grens.append(d)
        grens.append(einde)
        if len(grens) > 2 and grens[1] - grens[0] < KORT:
            del grens[1]
        if len(grens) > 2 and grens[-1] - grens[-2] < KORT:
            del grens[-2]
        for begin, eind in zip(grens, grens[1:], strict=False):
            if begin <= vandaag + VOORUIT:
                naam = next(
                    t["naam"]
                    for t in keten
                    if not t["tot"] or begin.isoformat() <= t["tot"]
                )
                uit.append({"begin": begin, "eind": eind, "naam": naam})
    return uit


def _dagen(begin: date, eind: date) -> list[date]:
    return [begin + timedelta(days=i) for i in range((eind - begin).days)]


def _ts(d: date, klok: time, tz: tzinfo) -> int:
    return int(datetime.combine(d, klok, tz).timestamp())


def verwachting(
    bron: Blokken, begin: date, eind: date, vandaag: date, tz: tzinfo
) -> tuple[Blokken, list[date]]:
    """Blokken voor de dagen vanaf vandaag, en de dagen zonder vergelijking."""
    per_dag: dict[date, list] = {}
    for (ts, duur), w in bron.items():
        t = datetime.fromtimestamp(ts, tz)
        if t.date() < vandaag:
            per_dag.setdefault(t.date(), []).append((t.time(), duur, w))
    uit: Blokken = {}
    zonder = []
    for d in _dagen(max(begin, vandaag), eind):
        rijen = next((per_dag[d - x] for x in TERUG if d - x in per_dag), None)
        if rijen is None:
            zonder.append(d)
            continue
        for klok, duur, w in rijen:
            som = uit.setdefault((_ts(d, klok, tz), duur), {})
            for k, v in w.items():
                som[k] = som.get(k, 0.0) + v
    return uit, zonder


def verwachte_prijzen(
    blokken: Blokken,
    tarieven: list[dict],
    prijzen: list[tuple[int, int, float]],
    tz: tzinfo,
) -> list[tuple[int, int, float]]:
    """Beursprijzen voor kwartieren die nog niet bekend zijn, bij dynamisch.

    Dezelfde tijd een of twee jaar eerder; anders het gemiddelde van dat uur.
    """
    markt = kosten.Markt(prijzen)
    uren: dict[int, list[float]] = {}
    for ts, _, p in prijzen:
        uren.setdefault(datetime.fromtimestamp(ts, tz).hour, []).append(p)
    uit = []
    for ts, duur in sorted(blokken):
        t = datetime.fromtimestamp(ts, tz)
        g = kosten.tarief_op(tarieven, "stroom", t.date())
        if not g or g["vorm"] != "dynamisch":
            continue
        for q in range(ts, ts + duur, 900):
            if markt.op(q) is not None:
                continue
            tijd = datetime.fromtimestamp(q, tz)
            p = next(
                (
                    x
                    for terug in TERUG
                    if (x := markt.op(_ts(tijd.date() - terug, tijd.time(), tz)))
                    is not None
                ),
                None,
            )
            if p is None and (rij := uren.get(tijd.hour)):
                p = sum(rij) / len(rij)
            if p is not None:
                uit.append((q, 900, p))
    return uit


def _naam(tarief: str) -> str:
    if tarief.startswith("blok"):
        return f"tijdblok {int(tarief[4:]) + 1}"
    return {"enkel": "", "anders": "buiten de blokken"}.get(tarief, tarief)


def rekening(
    blokken: Blokken,
    begin: date,
    eind: date,
    tarieven: list[dict],
    markt: kosten.Markt,
    tz: tzinfo,
    bonus: float = 0.0,
) -> dict[str, Any]:
    """De regels van de afrekening over [begin, eind)."""
    stroom = sorted(
        (t for t in tarieven if t["soort"] == "stroom"), key=lambda t: t["van"]
    )

    def periode(d: date) -> int | None:
        iso = d.isoformat()
        return next(
            (
                i
                for i, t in enumerate(stroom)
                if t["van"] <= iso and (not t["tot"] or iso <= t["tot"])
            ),
            None,
        )

    jaren: dict[date, Blokken] = {}
    jaar_van: dict[date, tuple[date, date] | None] = {}
    rijen = []
    for (ts, duur), w in sorted(blokken.items()):
        d = datetime.fromtimestamp(ts, tz).date()
        if not begin <= d < eind:
            continue
        if d not in jaar_van:
            jaar_van[d] = kosten.contractjaar(tarieven, d)
        if j := jaar_van[d]:
            jaren.setdefault(j[0], {})[(ts, duur)] = w
        rijen.append((ts, duur, d, w))
    saldi = {j: kosten.saldering(b, tarieven, tz)[0] for j, b in jaren.items()}

    # (soort regel, periode, tarief) → [kWh, euro]
    som: dict[tuple[str, int, str], list[float]] = {}
    zonder_prijs = 0.0

    def tel(soort: str, sleutel: tuple[int, str], kwh: float, euro: float) -> None:
        vak = som.setdefault((soort, *sleutel), [0.0, 0.0])
        vak[0] += kwh
        vak[1] += euro

    for ts, duur, d, w in rijen:
        i = periode(d)
        if i is None:
            continue
        net_in, net_uit = w.get("net_in", 0.0), w.get("net_uit", 0.0)
        p = kosten.prijs_op(tarieven, markt, ts, duur, tz)
        if p is None:
            zonder_prijs += net_in + net_uit
            continue
        jaar = jaar_van[d]
        saldo = saldi[jaar[0]].get(p.tarief, kosten.Saldo()) if jaar else kosten.Saldo()
        sleutel = (i, p.tarief)
        tel("levering", sleutel, net_in, net_in * p.inkoop)
        if p.salderen:
            weg, rest = net_uit * saldo.eigen, net_uit * saldo.rest
            tel("gesaldeerd", sleutel, weg, -weg * p.inkoop)
            tel("overschot", sleutel, rest, -rest * p.vergoeding)
        else:
            tel("vergoeding", sleutel, net_uit, -net_uit * p.vergoeding)
        tel("kosten", sleutel, net_uit, net_uit * p.kosten)

    vast: dict[int, list[float]] = {}  # periode → [dagen, vast, vermindering]
    gaten: list[date] = []
    for d in _dagen(begin, eind):
        i = periode(d)
        if i is None:
            gaten.append(d)
            continue
        a, b = kosten.vast_per_dag(tarieven, d)
        vak = vast.setdefault(i, [0, 0.0, 0.0])
        vak[0] += 1
        vak[1] += a
        vak[2] += b

    def dagmaand(iso: str) -> str:
        return f"{iso[8:10]}-{iso[5:7]}"

    def toevoeging(i: int) -> str:
        if len(vast) < 2:
            return ""
        t = stroom[i]
        van = max(t["van"], begin.isoformat())
        tot = min(t["tot"] or "9999", (eind - timedelta(days=1)).isoformat())
        return f", {dagmaand(van)} t/m {dagmaand(tot)}"

    regels: list[dict[str, Any]] = []

    def regel(groep: str, naam: str, bedrag: float, **meer: Any) -> None:
        regels.append(
            {"groep": groep, "naam": naam, "bedrag": round(bedrag, 2), **meer}
        )

    teksten = (
        ("levering", "Levering", "Afname"),
        ("gesaldeerd", "Teruglevering", "Gesaldeerd"),
        ("overschot", "Teruglevering", "Vergoeding overschot"),
        ("vergoeding", "Teruglevering", "Terugleververgoeding"),
        ("kosten", "Teruglevering", "Terugleverkosten"),
    )
    for soort, groep, tekst in teksten:
        for (s, i, tarief), (kwh, euro) in sorted(som.items()):
            # Een regel zonder kWh of bedrag zegt niets.
            if s != soort or kwh < 0.5 or (soort == "kosten" and abs(euro) < 0.005):
                continue
            naam = " ".join(x for x in (tekst, _naam(tarief)) if x)
            regel(
                groep,
                naam + toevoeging(i),
                euro,
                kwh=round(kwh, 1),
                prijs=round(abs(euro) / kwh, 5),
            )
    for i, (dagen, a, _) in sorted(vast.items()):
        g = stroom[i]["gegevens"]
        regel(
            "Vast",
            "Vaste leveringskosten" + toevoeging(i),
            a,
            dagen=dagen,
            per_maand=g["vast_per_maand"],
        )
    for i, (dagen, _, b) in sorted(vast.items()):
        if b:
            regel(
                "Vast",
                "Vermindering energiebelasting" + toevoeging(i),
                -b,
                dagen=dagen,
            )
    if bonus:
        regel("Extra", "Eenmalige bonus", -bonus)

    compleet = not gaten and zonder_prijs <= 1
    return {
        "regels": regels,
        "totaal": round(sum(r["bedrag"] for r in regels), 2) if compleet else None,
        "gaten": gaten,
        "zonder_prijs": round(zonder_prijs, 1),
        "maanden": max(1, round((eind - begin).days / kosten.DAGEN_PER_MAAND)),
        "periodes": [
            {"naam": stroom[i]["naam"], "dagen": int(dagen)}
            for i, (dagen, *_) in sorted(vast.items())
        ],
    }


def samenvat(dagen: list[date], schrijf: Callable[[date], str]) -> str:
    """Losse dagen als aaneengesloten reeksen: '1-1 t/m 14-1, 3-2'."""
    reeksen: list[list[date]] = []
    for d in dagen:
        if reeksen and d - reeksen[-1][1] == timedelta(days=1):
            reeksen[-1][1] = d
        else:
            reeksen.append([d, d])
    tekst = [
        schrijf(a) if a == b else f"{schrijf(a)} t/m {schrijf(b)}"
        for a, b in reeksen[:3]
    ]
    return ", ".join(tekst) + (" en meer" if len(reeksen) > 3 else "")

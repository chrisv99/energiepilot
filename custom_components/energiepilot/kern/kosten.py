"""Kosten uit verbruik, tarief en marktprijs. Er wordt nooit een bedrag bewaard.

Stroombedragen zijn in euro's: positief is betalen, negatief is ontvangen.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from functools import cache
from typing import Any

from .tapwater import Deel

SOORTEN = ("stroom", "warmte")
STROOM_TARIEVEN = ("vast", "dubbel", "blokken", "dynamisch")
BLOKDAGEN = ("alle", "week", "weekend", "weekend_feest")
# Salderen stopt voor iedereen op deze dag.
EINDE_SALDEREN = date(2027, 1, 1)
DAGEN_PER_JAAR = 365
DAGEN_PER_MAAND = DAGEN_PER_JAAR / 12


class Fout(ValueError):
    """Een tarief of meterstand klopt niet; de tekst is voor de gebruiker."""


def _getal(g: dict, naam: str, verplicht: bool = False) -> float:
    x = g.get(naam)
    if x in (None, ""):
        if verplicht:
            raise Fout(f"Vul {naam.replace('_', ' ')} in")
        return 0.0
    try:
        return float(str(x).replace(",", "."))
    except ValueError:
        raise Fout(f"{naam.replace('_', ' ')} is geen getal") from None


def _dagmaand(x: Any, wat: str) -> str:
    try:
        dag, maand = map(int, str(x).strip().replace("/", "-").split("-"))
        date(2000, maand, dag)
    except ValueError:
        raise Fout(f"Vul {wat} in als dag-maand, zoals 27-07") from None
    return f"{dag:02d}-{maand:02d}"


def _kloktijd(x: Any) -> str:
    try:
        uur, minuut = map(int, str(x).strip().replace(".", ":").split(":"))
    except ValueError:
        raise Fout("Vul de uren van een tijdblok in als 12:00") from None
    if not (0 <= uur < 24 and minuut in (0, 15, 30, 45)) and (uur, minuut) != (24, 0):
        raise Fout("De uren van een tijdblok moeten op een heel kwartier vallen")
    return f"{uur:02d}:{minuut:02d}"


def _controleer_blok(b: dict[str, Any]) -> dict[str, Any]:
    uit: dict[str, Any] = {
        "van": _kloktijd(b.get("van")),
        "tot": _kloktijd(b.get("tot")),
        "dagen": b.get("dagen") or "alle",
        "prijs": _getal(b, "prijs", True),
    }
    if uit["dagen"] not in BLOKDAGEN:
        raise Fout("Kies de dagen van het tijdblok")
    begin, eind = (str(b.get(k) or "").strip() for k in ("begin", "eind"))
    if bool(begin) != bool(eind):
        raise Fout("Vul bij een tijdblok het begin én het einde van de periode in")
    if begin:
        uit["begin"] = _dagmaand(begin, "het begin van de periode")
        uit["eind"] = _dagmaand(eind, "het einde van de periode")
    # Leeg is iets anders dan 0: dan gelden de kosten van het tarief zelf.
    if b.get("terugleverkosten") not in (None, ""):
        uit["terugleverkosten"] = _getal(b, "terugleverkosten")
    return uit


def controleer_tarief(t: dict[str, Any], anderen: Iterable[dict]) -> dict[str, Any]:
    """Geef het tarief in vaste vorm, of een Fout."""
    soort = t.get("soort")
    if soort not in SOORTEN:
        raise Fout("Onbekende energiesoort")
    try:
        van = date.fromisoformat(t.get("van") or "")
        tot = date.fromisoformat(t["tot"]) if t.get("tot") else None
    except ValueError:
        raise Fout("Vul een geldige datum in") from None
    if tot and tot < van:
        raise Fout("De einddatum ligt voor de begindatum")
    g = t.get("gegevens") or {}
    uit: dict[str, Any] = {"vast_per_maand": _getal(g, "vast_per_maand")}
    if abs(uit["vast_per_maand"]) > 1000:
        raise Fout("De vaste kosten per maand lijken te hoog; staat de komma goed?")
    if soort == "warmte":
        uit["prijs_per_gj"] = _getal(g, "prijs_per_gj", True)
    else:
        vorm = g.get("vorm")
        if vorm not in STROOM_TARIEVEN:
            raise Fout("Kies een soort tarief")
        uit["vorm"] = vorm
        if vorm == "vast":
            uit["prijs"] = _getal(g, "prijs", True)
        elif vorm == "dubbel":
            uit["prijs_normaal"] = _getal(g, "prijs_normaal", True)
            uit["prijs_dal"] = _getal(g, "prijs_dal", True)
            uit["dal_vanaf"] = 21 if str(g.get("dal_vanaf")) == "21" else 23
        elif vorm == "blokken":
            uit["prijs"] = _getal(g, "prijs", True)
            blokken = g.get("blokken") or []
            if not blokken:
                raise Fout("Voeg minstens één tijdblok toe")
            if len(blokken) > 24:
                raise Fout("Te veel tijdblokken")
            uit["blokken"] = []
            for n, b in enumerate(blokken, 1):
                try:
                    uit["blokken"].append(_controleer_blok(b))
                except Fout as fout:
                    raise Fout(f"Blok {n}: {fout}") from None
        else:
            uit["opslag"] = _getal(g, "opslag", True)
            uit["energiebelasting"] = _getal(g, "energiebelasting", True)
            uit["btw"] = _getal(g, "btw", True)
            # Optioneel: een opslag in procenten op teruglevering overdag.
            if bonus := _getal(g, "zonnebonus"):
                if not 0 < bonus <= 100:
                    raise Fout("Vul de zonnebonus in als percentage, zoals 10")
                uit["zonnebonus"] = bonus
        uit["vergoeding"] = _getal(g, "vergoeding")
        uit["terugleverkosten"] = _getal(g, "terugleverkosten")
        # Een bedrag met een min ervoor bedoelt hetzelfde.
        uit["vermindering_per_jaar"] = abs(_getal(g, "vermindering_per_jaar"))
        if uit["vermindering_per_jaar"] > 5000:
            raise Fout("De vermindering lijkt te hoog; staat de komma goed?")
        uit["salderen"] = bool(g.get("salderen"))
        # Ook zonder salderen: periodes met hetzelfde begin zijn één afrekening.
        if start := str(g.get("contractstart") or "").strip():
            uit["contractstart"] = _dagmaand(start, "het begin van het contract")
    for a in anderen:
        if a["soort"] != soort or a.get("id") == t.get("id"):
            continue
        a_tot = date.fromisoformat(a["tot"]) if a["tot"] else date.max
        if van <= a_tot and date.fromisoformat(a["van"]) <= (tot or date.max):
            raise Fout(f"Overlapt met '{a['naam']}'")
    return {
        "id": t.get("id"),
        "soort": soort,
        "naam": str(t.get("naam") or "").strip() or f"{soort} vanaf {van}",
        "van": van.isoformat(),
        "tot": tot.isoformat() if tot else None,
        "gegevens": uit,
    }


def tarief_op(tarieven: Iterable[dict], soort: str, d: date) -> dict | None:
    iso = d.isoformat()
    for t in tarieven:
        if (
            t["soort"] == soort
            and t["van"] <= iso
            and (not t["tot"] or iso <= t["tot"])
        ):
            return t["gegevens"]
    return None


def _pasen(jaar: int) -> date:
    a, b, c = jaar % 19, jaar // 100, jaar % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 19 * m) // 433
    maand = (h + m - 7 * n + 90) // 25
    return date(jaar, maand, (h + m - 7 * n + 33 * maand + 19) % 32)


@cache
def _feestdagen(jaar: int) -> frozenset[date]:
    pasen = _pasen(jaar)
    koningsdag = date(jaar, 4, 27)
    if koningsdag.weekday() == 6:
        koningsdag -= timedelta(days=1)
    return frozenset(
        {
            date(jaar, 1, 1),
            koningsdag,
            date(jaar, 12, 25),
            date(jaar, 12, 26),
            *(pasen + timedelta(days=n) for n in (1, 39, 50)),
        }
    )


def is_dal(t: datetime, dal_vanaf: int) -> bool:
    """Nacht, weekend of landelijke feestdag."""
    if t.hour < 7 or t.hour >= dal_vanaf or t.weekday() >= 5:
        return True
    return t.date() in _feestdagen(t.year)


def _in_blok(b: dict[str, Any], t: datetime) -> bool:
    if b.get("begin"):
        # Als maand-dag zijn datums als tekst te vergelijken.
        nu = f"{t.day:02d}-{t.month:02d}"
        nu, begin, eind = (x[3:] + x[:2] for x in (nu, b["begin"], b["eind"]))
        if not (begin <= nu <= eind if begin <= eind else nu >= begin or nu <= eind):
            return False
    weekend = t.weekday() >= 5
    if b["dagen"] == "week" and weekend:
        return False
    if b["dagen"] == "weekend" and not weekend:
        return False
    if (
        b["dagen"] == "weekend_feest"
        and not weekend
        and t.date() not in _feestdagen(t.year)
    ):
        return False
    van, tot, klok = b["van"], b["tot"], f"{t.hour:02d}:{t.minute:02d}"
    if tot == "00:00":
        tot = "24:00"
    # Een blok mag over middernacht lopen; begin gelijk aan einde is de hele dag.
    return van <= klok < tot if van < tot else klok >= van or klok < tot


def _vaste_prijs(g: dict, t: datetime) -> tuple[str, float | None, float]:
    """(tarief, inkoopprijs, terugleverkosten); bij dynamisch is er geen prijs."""
    kosten = g["terugleverkosten"]
    if g["vorm"] == "vast":
        return "enkel", g["prijs"], kosten
    if g["vorm"] == "dubbel":
        naam = "dal" if is_dal(t, g["dal_vanaf"]) else "normaal"
        return naam, g[f"prijs_{naam}"], kosten
    if g["vorm"] == "blokken":
        # Het eerste blok dat past geldt; buiten de blokken de gewone prijs.
        for i, b in enumerate(g["blokken"]):
            if _in_blok(b, t):
                return f"blok{i}", b["prijs"], b.get("terugleverkosten", kosten)
        return "anders", g["prijs"], kosten
    return "enkel", None, kosten


class Markt:
    """Kale beursprijs op een tijdstip, en of de zon dan op is."""

    def __init__(
        self,
        prijzen: Iterable[tuple[int, int, float]] = (),
        zon_op: Callable[[float], bool] | None = None,
    ) -> None:
        self.rijen = sorted(prijzen)
        self.starts = [r[0] for r in self.rijen]
        self.zon_op = zon_op

    def op(self, ts: float) -> float | None:
        i = bisect_right(self.starts, ts) - 1
        if i < 0:
            return None
        start, duur, prijs = self.rijen[i]
        return prijs if ts < start + duur else None

    def vergoeding(self, g: dict, kaal: float, ts: float) -> float:
        """Wat een dynamisch contract voor een kwartier teruglevering geeft."""
        x = kaal + g["vergoeding"]
        bonus = g.get("zonnebonus", 0)
        # Alleen als het bedrag positief is; het midden van het kwartier telt.
        if bonus and x > 0 and self.zon_op and self.zon_op(ts + 450):
            x *= 1 + bonus / 100
        return x


@dataclass(frozen=True)
class Prijs:
    inkoop: float  # € per kWh van het net
    vergoeding: float  # € per teruggeleverde kWh zonder salderen
    kosten: float  # terugleverkosten per kWh
    salderen: bool
    tarief: str = "enkel"  # waarbinnen gesaldeerd wordt, zoals normaal of dal


def prijs_op(
    tarieven: list[dict], markt: Markt, ts: int, duur: int, tz: tzinfo
) -> Prijs | None:
    t = datetime.fromtimestamp(ts, tz)
    return _prijs(tarief_op(tarieven, "stroom", t.date()), markt, t, ts, duur)


def _prijs(
    g: dict | None, markt: Markt, t: datetime, ts: int, duur: int
) -> Prijs | None:
    if g is None:
        return None
    vergoeding = g["vergoeding"]
    naam, p, terugleverkosten = _vaste_prijs(g, t)
    if p is None:
        # Een uurblok uit de historie krijgt het gemiddelde van zijn kwartieren.
        delen = [(x, markt.op(x)) for x in range(ts, ts + duur, 900)]
        delen = [(x, kaal) for x, kaal in delen if kaal is not None]
        if not delen:
            return None
        kaal = sum(k for _, k in delen) / len(delen)
        p = (kaal + g["opslag"] + g["energiebelasting"]) * (1 + g["btw"] / 100)
        # Bij dynamisch is de vergoeding de beursprijs plus of min een opslag.
        vergoeding = sum(markt.vergoeding(g, k, x) for x, k in delen) / len(delen)
    return Prijs(
        p,
        vergoeding,
        terugleverkosten,
        g["salderen"] and t.date() < EINDE_SALDEREN,
        naam,
    )


def _op_dag(start: tuple[int, int], jaar: int) -> date:
    try:
        return date(jaar, start[1], start[0])
    except ValueError:  # 29 februari
        return date(jaar, 3, 1)


def _contractstart(t: dict) -> tuple[int, int]:
    """(dag, maand): die van de periode zelf, tenzij er een andere bij staat."""
    if start := t["gegevens"].get("contractstart"):
        dag, maand = start.split("-")
        return int(dag), int(maand)
    van = date.fromisoformat(t["van"])
    return van.day, van.month


def contractjaar(tarieven: list[dict], d: date) -> tuple[date, date] | None:
    """Eerste dag en de dag erna van het salderingsjaar, als er gesaldeerd wordt.

    Loopt van het begin van het contract (of de verjaardag ervan) tot een jaar
    later, het einde van het contract of het einde van het salderen.
    """
    iso = d.isoformat()
    t = next(
        (
            t
            for t in tarieven
            if t["soort"] == "stroom"
            and t["van"] <= iso
            and (not t["tot"] or iso <= t["tot"])
        ),
        None,
    )
    if not t or not t["gegevens"]["salderen"] or d >= EINDE_SALDEREN:
        return None
    start = _contractstart(t)
    begin = _op_dag(start, d.year)
    if begin > d:
        begin = _op_dag(start, d.year - 1)
    eind = min(_op_dag(start, begin.year + 1), EINDE_SALDEREN)
    # Een prijswijziging binnen het contract is een aansluitende periode waarbij
    # hetzelfde begin is ingevuld; anders is het een nieuw contract.
    while t and t["tot"]:
        na = date.fromisoformat(t["tot"]) + timedelta(days=1)
        t = next(
            (
                x
                for x in tarieven
                if x["soort"] == "stroom"
                and x["van"] == na.isoformat()
                and x["gegevens"].get("contractstart")
                and _contractstart(x) == start
            ),
            None,
        )
        if t is None:
            eind = min(eind, na)
    return begin, eind


@dataclass(frozen=True)
class Saldo:
    """Wat een teruggeleverde kWh in een tarief waard is door het salderen."""

    eigen: float = 1.0  # deel dat wegvalt tegen de prijs van dat moment
    rest: float = 0.0  # deel dat de vergoeding krijgt


def verdeel_saldo(
    ingekocht: dict[str, float], teruggeleverd: dict[str, float]
) -> dict[str, Saldo]:
    """Saldo per tarief, zoals op een jaarnota.

    Wat er is teruggeleverd valt weg tegen de prijs van het eigen tarief, ook als
    er in dat tarief meer is teruggeleverd dan afgenomen en de rest van de afname
    in een ander tarief zit. Alleen wat er over alle tarieven samen meer is
    teruggeleverd dan afgenomen krijgt de vergoeding.
    """
    uit = {n: v for n, v in teruggeleverd.items() if v > 0}
    overschot = {n: max(v - ingekocht.get(n, 0.0), 0.0) for n, v in uit.items()}
    ruimte = sum(max(v - uit.get(n, 0.0), 0.0) for n, v in ingekocht.items())
    te_verdelen = sum(overschot.values())
    dekking = min(1.0, ruimte / te_verdelen) if te_verdelen > 0 else 0.0
    saldi = {}
    for n, v in uit.items():
        rest = overschot[n] / v * (1 - dekking)
        saldi[n] = Saldo(1 - rest, rest)
    return saldi


def saldering(
    blokken: dict[tuple[int, int], dict[str, float]], tarieven: list[dict], tz: tzinfo
) -> tuple[dict[str, Saldo], dict[str, Saldo]]:
    """Saldo per tarief over een heel contractjaar, met en zonder batterij."""
    stroom_ = sorted((t for t in tarieven if t["soort"] == "stroom"), key=_van)
    kwh: list[dict[str, float]] = [{}, {}, {}, {}]
    dag, g = None, None
    for (ts, _), w in sorted(blokken.items()):
        t = datetime.fromtimestamp(ts, tz)
        # De blokken staan op volgorde: het tarief hoeft maar één keer per dag.
        if (d := t.date()) != dag:
            dag, iso = d, d.isoformat()
            # Ontbreekt de prijs van het begin van het contract, dan telt de
            # indeling van de eerstvolgende periode.
            g = tarief_op(stroom_, "stroom", d) or next(
                (x["gegevens"] for x in stroom_ if x["van"] > iso), None
            )
        naam = _vaste_prijs(g, t)[0] if g else "enkel"
        paar = ((w.get("net_in", 0.0), w.get("net_uit", 0.0)), zonder_batterij(w))
        for i, (in_, uit) in enumerate(paar):
            kwh[2 * i][naam] = kwh[2 * i].get(naam, 0.0) + in_
            kwh[2 * i + 1][naam] = kwh[2 * i + 1].get(naam, 0.0) + uit
    return verdeel_saldo(kwh[0], kwh[1]), verdeel_saldo(kwh[2], kwh[3])


def _van(t: dict) -> str:
    return t["van"]


def zonder_batterij(w: dict[str, float]) -> tuple[float, float]:
    """(van het net, teruglevering) als er geen batterij was geweest."""
    laden, ontladen = w.get("laden", 0.0), w.get("ontladen", 0.0)
    if not laden and not ontladen:
        return w.get("net_in", 0.0), w.get("net_uit", 0.0)
    g = w.get("net_in", 0.0) - w.get("net_uit", 0.0) - laden + ontladen
    return max(g, 0.0), max(-g, 0.0)


def bedragen(p: Prijs, kwh_in: float, kwh_uit: float, saldo: Saldo) -> tuple:
    """(inkoop, teruglevering) in euro's."""
    waarde = p.vergoeding
    if p.salderen:
        waarde = saldo.eigen * p.inkoop + saldo.rest * p.vergoeding
    return kwh_in * p.inkoop, -kwh_uit * (waarde - p.kosten)


def vast_per_dag(tarieven: list[dict], d: date) -> tuple[float, float]:
    """(vaste kosten, vermindering energiebelasting) van stroom op een dag."""
    g = tarief_op(tarieven, "stroom", d)
    if g is None:
        return 0.0, 0.0
    return (
        g["vast_per_maand"] / DAGEN_PER_MAAND,
        g.get("vermindering_per_jaar", 0.0) / DAGEN_PER_JAAR,
    )


def _leeg() -> dict[str, Any]:
    return {
        "inkoop": 0.0,
        "teruglevering": 0.0,
        "vast": 0.0,
        "vermindering": 0.0,
        "zonder": 0.0,
        "zonder_prijs": 0.0,
        "gekocht": 0.0,
        "apparaten": {},
        "prijzen": [],
        "bekend": False,
    }


def stroom(
    blokken: dict[tuple[int, int], dict[str, float]],
    grenzen: list[int],
    dagen: Iterable[date],
    tarieven: list[dict],
    markt: Markt,
    saldi: dict[date, tuple[dict[str, Saldo], dict[str, Saldo]]],
    tz: tzinfo,
) -> list[dict[str, Any]]:
    """Kosten per staaf.

    `blokken` is (begin, duur) → kWh per sleutel. `dagen` zijn de dagen waarvoor
    vaste kosten gelden. `saldi` geeft per begin van een contractjaar het
    saldo per tarief, met en zonder batterij.
    """
    uit = [_leeg() for _ in grenzen[:-1]]
    dag, g = None, None
    met: dict[str, Saldo] = {}
    zonder: dict[str, Saldo] = {}
    for (ts, duur), w in sorted(blokken.items()):
        if not grenzen[0] <= ts < grenzen[-1]:
            continue
        v = uit[bisect_right(grenzen, ts) - 1]
        t = datetime.fromtimestamp(ts, tz)
        # De blokken staan op volgorde: tarief en saldo één keer per dag opzoeken.
        if (d := t.date()) != dag:
            dag, g = d, tarief_op(tarieven, "stroom", d)
            jaar = contractjaar(tarieven, d)
            met, zonder = saldi.get(jaar[0], ({}, {})) if jaar else ({}, {})
        p = _prijs(g, markt, t, ts, duur)
        net_in, net_uit = w.get("net_in", 0.0), w.get("net_uit", 0.0)
        if p is None:
            v["zonder_prijs"] += net_in + net_uit
            continue
        inkoop, terug = bedragen(p, net_in, net_uit, met.get(p.tarief, Saldo()))
        v["bekend"] = True
        v["inkoop"] += inkoop
        v["teruglevering"] += terug
        v["zonder"] += sum(
            bedragen(p, *zonder_batterij(w), zonder.get(p.tarief, Saldo()))
        )
        v["gekocht"] += net_in
        v["prijzen"].append(p.inkoop)
        for k, kwh in w.items():
            if k.startswith(("apparaat:", "deel:")):
                v["apparaten"][k] = v["apparaten"].get(k, 0.0) + kwh * p.inkoop
    for d in dagen:
        vast, vermindering = vast_per_dag(tarieven, d)
        middag = datetime(d.year, d.month, d.day, 12, tzinfo=tz).timestamp()
        if grenzen[0] <= middag < grenzen[-1]:
            # Bij een dag in uren of kwartieren worden de vaste kosten niet verdeeld.
            i = bisect_right(grenzen, middag) - 1
            if grenzen[i + 1] - grenzen[i] >= 23 * 3600:
                uit[i]["vast"] += vast
                uit[i]["vermindering"] += vermindering
    return [_rond(v) for v in uit]


def _rond(v: dict[str, Any]) -> dict[str, Any] | None:
    if not v["bekend"] and not v["vast"] and not v["vermindering"]:
        return (
            {"zonder_prijs": round(v["zonder_prijs"], 3)} if v["zonder_prijs"] else None
        )
    met = v["inkoop"] + v["teruglevering"]
    prijs = None
    if v["gekocht"] > 0:
        prijs = v["inkoop"] / v["gekocht"]
    elif v["prijzen"]:
        prijs = sum(v["prijzen"]) / len(v["prijzen"])
    return {
        "inkoop": round(v["inkoop"], 4),
        "teruglevering": round(v["teruglevering"], 4),
        "vast": round(v["vast"], 4),
        "vermindering": round(v["vermindering"], 4),
        "totaal": round(met + v["vast"] - v["vermindering"], 4),
        "met": round(met, 4),
        "zonder": round(v["zonder"], 4),
        "bespaard": round(v["zonder"] - met, 4),
        "prijs": None if prijs is None else round(prijs, 5),
        "gekocht": round(v["gekocht"], 3),
        "zonder_prijs": round(v["zonder_prijs"], 3),
        "apparaten": {k: round(x, 4) for k, x in v["apparaten"].items()},
    }


def prijsblokken(
    begin: int, eind: int, tarieven: list[dict], markt: Markt, tz: tzinfo
) -> list[dict[str, Any]]:
    """Inkoopprijs per kwartier, voor de prijsgrafiek van een dag."""
    uit = []
    for ts in range(begin, eind, 900):
        p = prijs_op(tarieven, markt, ts, 900, tz)
        uit.append(
            {
                "van": datetime.fromtimestamp(ts, UTC).isoformat(),
                "prijs": None if p is None else round(p.inkoop, 5),
            }
        )
    return uit


# ── stadsverwarming ──


@dataclass
class Brondag:
    """Eén dag van de gekoppelde bron; kosten zijn None als de bron ze niet geeft."""

    gj: float = 0.0
    kosten: float | None = None
    vast: float | None = None
    uren: int = 0


def warmte_van_bron(
    uren: Iterable[tuple[int, float, float | None, float | None]], tz: tzinfo
) -> dict[date, Brondag]:
    uit: dict[date, Brondag] = {}
    for ts, gj, kosten, vast in uren:
        d = uit.setdefault(datetime.fromtimestamp(ts, tz).date(), Brondag())
        d.gj += gj
        d.uren += 1
        if kosten is not None:
            d.kosten = (d.kosten or 0.0) + kosten
        if vast is not None:
            d.vast = (d.vast or 0.0) + vast
    for d in uit.values():
        # Van de eerste maand geeft Eneco verbruik met 0 euro: dan is de prijs
        # onbekend, want vaste kosten zijn er elke dag.
        if d.gj > 0 and not d.kosten and not d.vast:
            d.kosten = d.vast = None
    return uit


def warmte_per_dag(
    standen: list[tuple[str, float, bool]],
    maanden: dict[str, float],
    bron: dict[date, Brondag] | None = None,
) -> dict[date, tuple[float, bool]]:
    """Dag → (GJ, geschat). Een stand geldt aan het begin van zijn dag.

    Dagen van de gekoppelde bron gaan voor. Wat zelf is ingevoerd vult de
    andere dagen, zonder het deel dat de bron al telt.
    """
    bron = bron or {}
    uit: dict[date, tuple[float, bool]] = {}

    def verdeel(a: date, n: int, gj: float, geschat: bool) -> None:
        dagen = [a + timedelta(days=i) for i in range(n)]
        open_ = [d for d in dagen if d not in bron]
        rest = max(0.0, gj - sum(bron[d].gj for d in dagen if d in bron))
        for d in open_:
            uit[d] = (rest / len(open_), geschat or len(open_) < n)

    rij = sorted(standen)
    for (d1, s1, _), (d2, s2, nieuw) in zip(rij, rij[1:], strict=False):
        a, b = date.fromisoformat(d1), date.fromisoformat(d2)
        if nieuw or s2 < s1:
            continue
        n = (b - a).days
        # Precies een hele maand is niet geschat.
        verdeel(a, n, s2 - s1, not (a.day == 1 and b.day == 1 and n <= 31))
    for maand, gj in maanden.items():
        jaar, m = map(int, maand.split("-"))
        a = date(jaar, m, 1)
        verdeel(a, (date(jaar + m // 12, m % 12 + 1, 1) - a).days, gj, False)
    return uit | {d: (b.gj, False) for d, b in bron.items()}


def warmte(
    per_dag: dict[date, tuple[float, bool]],
    grenzen: list[int],
    dagen: Iterable[date],
    tarieven: list[dict],
    tz: tzinfo,
    bron: dict[date, Brondag] | None = None,
    splitsing: dict[date, Deel] | None = None,
) -> list[dict[str, Any] | None]:
    """Kosten van de bron zelf gaan voor; anders geldt het ingevulde tarief."""
    bron = bron or {}
    splitsing = splitsing or {}
    uit = [
        {
            "gj": 0.0,
            "verbruik": 0.0,
            "vast": 0.0,
            "geschat": False,
            "bron": False,
            "er": False,
            "deel": None,
        }
        for _ in grenzen[:-1]
    ]
    for d in dagen:
        middag = datetime(d.year, d.month, d.day, 12, tzinfo=tz).timestamp()
        if not grenzen[0] <= middag < grenzen[-1]:
            continue
        v = uit[bisect_right(grenzen, middag) - 1]
        g = tarief_op(tarieven, "warmte", d)
        b = bron.get(d)
        if d in per_dag:
            gj, geschat = per_dag[d]
            v["er"] = True
            v["gj"] += gj
            v["geschat"] |= geschat
            v["bron"] |= b is not None
            euro = 0.0
            if b and b.kosten is not None:
                euro = b.kosten
            elif g:
                euro = gj * g["prijs_per_gj"]
            v["verbruik"] += euro
            if b and (s := splitsing.get(d)):
                deel = v["deel"] = v["deel"] or [0.0, 0.0, 0.0, 0.0, False]
                prijs = euro / gj if gj > 0 else 0.0
                deel[0] += s.tapwater
                deel[1] += s.tapwater * prijs
                deel[2] += s.verwarming
                deel[3] += s.verwarming * prijs
                deel[4] |= s.geschat
        if b and b.vast is not None:
            v["vast"] += b.vast
        elif g:
            v["er"] = True
            v["vast"] += g["vast_per_maand"] / DAGEN_PER_MAAND
    return [
        None
        if not v["er"]
        else {
            "gj": round(v["gj"], 3),
            "verbruik": round(v["verbruik"], 4),
            "vast": round(v["vast"], 4),
            "totaal": round(v["verbruik"] + v["vast"], 4),
            "geschat": v["geschat"],
            "bron": v["bron"],
            "splitsing": _splitsing(v),
        }
        for v in uit
    ]


def _splitsing(v: dict[str, Any]) -> dict[str, Any] | None:
    """Tapwater, verwarming en wat niet te splitsen was; samen het verbruik."""
    if v["deel"] is None:
        return None
    tap, tap_euro, warm, warm_euro, geschat = v["deel"]

    def post(gj: float, euro: float) -> dict[str, float]:
        return {"gj": round(max(0.0, gj), 4), "kosten": round(euro, 4)}

    return {
        "tapwater": post(tap, tap_euro),
        "verwarming": post(warm, warm_euro),
        "rest": post(v["gj"] - tap - warm, v["verbruik"] - tap_euro - warm_euro),
        "geschat": geschat,
    }


def controleer_warmte(
    standen: list[tuple[str, float, bool]],
    sleutel: str,
    waarde: float | None,
    nieuw: bool,
) -> None:
    try:
        date.fromisoformat(sleutel if len(sleutel) == 10 else f"{sleutel}-01")
    except ValueError:
        raise Fout("Vul een geldige datum of maand in") from None
    if waarde is None:
        return
    if not 0 <= waarde < 1e9:
        raise Fout("De waarde kan niet negatief zijn")
    if len(sleutel) != 10:
        return
    voor = [s for s in standen if s[0] < sleutel]
    na = [s for s in standen if s[0] > sleutel]
    if voor and waarde < voor[-1][1] and not nieuw:
        raise Fout("Lager dan de vorige stand; vink 'nieuwe meter' aan")
    if na and waarde > na[0][1] and not na[0][2]:
        raise Fout("Hoger dan de stand erna")

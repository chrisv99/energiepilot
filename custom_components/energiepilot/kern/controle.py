"""Van meterstanden naar verbruik, bestand tegen rare waarden.

`verwerk` krijgt per meter steeds de volgende stand en geeft terug hoeveel er
in welk tijdvak bij kwam. De toestand (`Meterstaat`) gaat samen met het
verbruik in één keer naar de database. Een herstart op welk moment dan ook
telt daardoor niets dubbel en slaat niets over.

Regels:
- een kleine terugval (afronding) telt als stilstand;
- een toename die past bij het grootste vermogen van de meter telt meteen;
- een daling of te grote sprong moet eerst bevestigd worden: minstens drie
  metingen over een kwartier die onderling kloppen. Komt de oude reeks terug,
  dan was het een uitschieter;
- een bevestigde sprong is, in deze volgorde: de terugkeer naar het vorige
  niveau, het inhalen van een sensor die stilstond, een teller die overliep
  (Envoy: 2^32 wattseconde per omvormer), of een nieuw niveau. Bij een nieuw
  niveau wordt alleen de toename tijdens de sprong geschat.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Any

OVERLOOP_KWH = 2**32 / 3_600_000
MAX_OVERLOPEN = 20
MARGE_KWH = 0.05
VENSTER_S = 300  # zo ver terug kan een toename ontstaan zijn bij een trage sensor
GAT_S = 150  # langer geen meting dan dit: er zit een gat in de metingen
BEVESTIG_AANTAL = 3
BEVESTIG_S = 900
VORIG_GELDIG_S = 7 * 86400


@dataclass
class Vorig:
    """Het niveau vóór de laatste sprong, voor als de meter daarnaar terugkeert."""

    ts: float
    stand: float
    geteld: float = 0.0


@dataclass
class Meterstaat:
    """Wat er van een meter onthouden wordt tussen twee metingen."""

    ts: float | None = None  # laatste meting die telde
    stand: float | None = None
    gewijzigd: float | None = None  # sinds wanneer de stand gelijk is
    kandidaten: list[list[float]] = field(default_factory=list)  # [ts, stand]
    vorig: Vorig | None = None
    # Energie volgens de vermogenssensor sinds `gewijzigd`; None = geen sensor.
    # Alleen om stilstand te melden: dit komt nooit in verbruik of kosten.
    tweede: float | None = None
    tweede_ts: float | None = None

    def naar_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def uit_dict(cls, d: dict[str, Any] | None) -> Meterstaat:
        if not d:
            return cls()
        v = d.get("vorig")
        return cls(**{**d, "vorig": Vorig(**v) if v else None})


@dataclass(frozen=True)
class Toename:
    """Energie die tussen `van` en `tot` bij kwam."""

    van: float
    tot: float
    kwh: float
    geschat: bool = False


@dataclass(frozen=True)
class Afwijking:
    """Een waarde die niet zomaar is meegeteld."""

    van: float
    tot: float
    oud: float
    nieuw: float
    gebruikt: float
    reden: str  # uitschieter, terug, inhaal, overloop, niveau


@dataclass
class Uitkomst:
    toenames: list[Toename] = field(default_factory=list)
    afwijkingen: list[Afwijking] = field(default_factory=list)
    # Tijdvakken waarover gemeten is, ook als er niets bij kwam
    dekking: list[tuple[float, float]] = field(default_factory=list)


def _mogelijk(max_kw: float, seconden: float) -> float:
    return max_kw * max(seconden, 0) / 3600 + MARGE_KWH


def _past(vanaf_ts: float, vanaf: float, ts: float, stand: float, kw: float) -> bool:
    """Kan de meter in deze tijd van `vanaf` naar `stand` gelopen zijn?"""
    d = stand - vanaf
    return -MARGE_KWH <= d <= _mogelijk(kw, max(ts - vanaf_ts, VENSTER_S))


def verwerk(
    s: Meterstaat,
    ts: float,
    stand: float | None,
    max_kw: float,
    vermogen_w: float | None = None,
) -> Uitkomst:
    """Verwerk één meting; `s` wordt bijgewerkt. `stand` None = geen waarde.

    `vermogen_w` heeft geen invloed op de uitkomst, alleen op `s.tweede`.
    """
    uit = Uitkomst()
    _tel_vermogen(s, ts, vermogen_w, max_kw)
    if stand is None or not math.isfinite(stand) or stand < 0:
        return uit
    if s.ts is None or s.stand is None:
        s.ts, s.stand, s.gewijzigd = ts, stand, ts
        return uit
    if ts <= s.ts or (stand == 0 and s.stand > MARGE_KWH):
        # Klok teruggezet, of een sensor die even 0 geeft in plaats van niets.
        # Een echt teruggezette meter telt daarna op en komt vanzelf langs.
        return uit
    if s.vorig is not None and ts - s.vorig.ts > VORIG_GELDIG_S:
        s.vorig = None

    if _past(s.ts, s.stand, ts, stand, max_kw):
        if s.kandidaten:
            k_ts, k = s.kandidaten[-1]
            if not _past(k_ts, k, ts, stand, max_kw):
                uit.afwijkingen.append(
                    Afwijking(s.kandidaten[0][0], ts, s.stand, k, 0.0, "uitschieter")
                )
            _wis_kandidaten(s)
        _tel(s, uit, ts, stand)
        return uit

    if s.kandidaten and not _past(*s.kandidaten[-1], ts, stand, max_kw):
        _wis_kandidaten(s)
    s.kandidaten.append([ts, stand])
    if len(s.kandidaten) >= BEVESTIG_AANTAL and ts - s.kandidaten[0][0] >= BEVESTIG_S:
        _aanvaard(s, uit, max_kw)
    return uit


def _tel_vermogen(
    s: Meterstaat, ts: float, vermogen_w: float | None, max_kw: float
) -> None:
    if vermogen_w is None or not math.isfinite(vermogen_w):
        s.tweede_ts = None
        return
    if s.tweede_ts is not None and 0 < ts - s.tweede_ts <= GAT_S:
        w = min(max(vermogen_w, 0), max_kw * 1000)
        s.tweede = (s.tweede or 0) + w * (ts - s.tweede_ts) / 3_600_000
    s.tweede_ts = ts


def _wis_kandidaten(s: Meterstaat) -> None:
    s.kandidaten = []


def _tel(s: Meterstaat, uit: Uitkomst, ts: float, stand: float) -> None:
    """Een gewone meting."""
    d = stand - s.stand
    uit.dekking.append((s.ts, ts))
    if d > 0:
        gat = ts - s.ts
        venster = gat if gat > GAT_S else min(ts - s.gewijzigd, VENSTER_S)
        # Liep de meting door, dan is dit gewoon gemeten; na een gat is de
        # verdeling over de kwartieren een schatting.
        uit.toenames.append(Toename(ts - venster, ts, d, gat > GAT_S))
        s.stand, s.gewijzigd = stand, ts
        s.tweede = None if s.tweede is None else 0.0
        if s.vorig is not None:
            s.vorig.geteld += d
    s.ts = ts


def _aanvaard(s: Meterstaat, uit: Uitkomst, max_kw: float) -> None:
    """De sprong is bevestigd: bepaal wat er tijdens de sprong bij kwam."""
    kand = s.kandidaten
    k_ts, k = kand[0]
    d = k - s.stand
    stil = k_ts - s.gewijzigd
    grens = _mogelijk(max_kw, stil)
    van = s.ts
    reden, kwh = "niveau", None

    v = s.vorig
    if v is not None and (-MARGE_KWH <= k - v.stand <= _mogelijk(max_kw, k_ts - v.ts)):
        reden, kwh, van = "terug", max(k - v.stand - v.geteld, 0.0), v.ts
        v = None
    elif 0 < d <= grens:
        reden, kwh, van = "inhaal", d, s.gewijzigd
        v = None
    else:
        v = Vorig(s.ts, s.stand)
        if d < 0:
            n = math.ceil(-d / OVERLOOP_KWH)
            x = d + n * OVERLOOP_KWH
            if n <= MAX_OVERLOPEN and x <= grens:
                reden, kwh, van = "overloop", x, s.gewijzigd
        if kwh is None:
            tempo = (kand[-1][1] - k) / (kand[-1][0] - k_ts)
            kwh = min(max(tempo, 0) * (k_ts - s.ts), grens)

    uit.dekking.append((s.ts, k_ts))
    uit.toenames.append(Toename(van, k_ts, kwh, True))
    uit.afwijkingen.append(Afwijking(van, k_ts, s.stand, k, kwh, reden))
    if v is not None:
        v.geteld = kwh
    s.vorig = v
    s.ts, s.stand, s.gewijzigd = k_ts, k, k_ts
    rest = kand[1:]
    _wis_kandidaten(s)
    s.tweede = None if s.tweede is None else 0.0
    for r_ts, r in rest:
        _tel(s, uit, r_ts, r)

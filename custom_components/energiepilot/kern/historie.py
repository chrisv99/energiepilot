"""Uurstanden van vroeger omrekenen naar verbruik, met dezelfde regels als live."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from .controle import MARGE_KWH, Afwijking, Meterstaat, verwerk
from .meten import KWARTIER_S, UUR_S, Blok, Gewicht, verdeel

Reeks = Sequence[tuple[float, float]]  # (tijdstip, stand)


@dataclass
class Historie:
    """Verbruik van vóór de eerste eigen meting van een meter."""

    eerste: int = 0  # begin van het eerste uur
    grens: int = 0  # tot hier uren, daarna kwartieren
    uren: dict[int, Blok] = field(default_factory=dict)
    kwartieren: dict[int, Blok] = field(default_factory=dict)
    afwijkingen: list[Afwijking] = field(default_factory=list)


def stilgevallen(reeksen: Iterable[Reeks], net: Reeks) -> set[float]:
    """Tijdstippen waarop Home Assistant waarschijnlijk uit stond.

    De recorder vult zo'n tijd met de oude stand. Dat herken je eraan dat geen
    enkele meter beweegt, ook die van het net niet.
    """

    def beweegt(r: Reeks) -> set[float]:
        return {ts for (_, a), (ts, b) in zip(r, r[1:], strict=False) if a != b}

    levend = set().union(*(beweegt(r) for r in reeksen))
    return {ts for ts, _ in net[1:]} - levend


def herzien(eigen: Reeks, nu: Reeks) -> int | None:
    """Index in `nu` vanaf waar de historie later is veranderd, of None.

    `eigen` zijn de standen zoals wij ze zelf zagen, `nu` wat Home Assistant er
    nu van zegt. Een apparaatteller kan achteraf met terugwerkende kracht gevuld
    zijn. Eén stand mag afwijken: een meter die net op de grens verspringt.
    """
    gezien = {int(ts): stand for ts, stand in eigen}
    anders = []
    for i, (ts, stand) in enumerate(nu):
        if (zelf := gezien.get(int(ts))) is None:
            continue
        buren = [r[1] for r in nu[max(i - 1, 0) : i + 2]] + [stand]
        if not min(buren) - MARGE_KWH <= zelf <= max(buren) + MARGE_KWH:
            anders.append(i)
    return anders[0] if len(anders) >= 3 else None


def _tel_op(doel: dict[int, Blok], start: int, b: Blok) -> None:
    hier = doel.setdefault(start, Blok())
    hier.kwh += b.kwh
    hier.gedekt_s += b.gedekt_s
    hier.geschat |= b.geschat


def reken(
    rijen: Reeks,
    naad: tuple[float, float],
    max_kw: float,
    *,
    stil: set[float] | Mapping[float, object] = frozenset(),
    gewicht: Gewicht | None = None,
    met_naad: bool = True,
) -> Historie | None:
    """Verbruik per uur tot aan `naad`, de eerste eigen meting (tijdstip, stand).

    Het stukje van het laatste hele uur tot de naad gaat naar kwartieren, zodat
    de reeks precies aansluit. None = geen uurstanden van vóór de naad.
    """
    rijen = [r for r in rijen if r[0] <= naad[0]]
    rijen = [r for i, r in enumerate(rijen) if i == 0 or r[0] not in stil]
    if not rijen:
        return None
    s = Meterstaat()
    uit = Historie(eerste=int(rijen[0][0]))
    for ts, stand in rijen:
        u = verwerk(s, ts, stand, max_kw)
        for start, b in verdeel(u, UUR_S, gewicht).items():
            _tel_op(uit.uren, start, b)
        uit.afwijkingen += u.afwijkingen
    uit.grens = int(rijen[-1][0])
    if met_naad and naad[0] > uit.grens:
        u = verwerk(s, *naad, max_kw)
        for start, b in verdeel(u, KWARTIER_S, gewicht).items():
            if start < uit.grens:
                # Een inhaalsprong die verder teruggaat dan het laatste uur.
                _tel_op(uit.uren, start // UUR_S * UUR_S, b)
            else:
                _tel_op(uit.kwartieren, start, b)
        uit.afwijkingen += u.afwijkingen
    return uit

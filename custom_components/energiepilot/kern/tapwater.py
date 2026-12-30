"""Warmte splitsen in verwarming en tapwater, met de verwarmtijd van de thermostaat.

Verwarmt de thermostaat niet, dan is alle warmte tapwater. Verwarmt hij wel, dan
gaat er af wat verwarmen in die tijd normaal kost; de rest is tapwater. Wat
normaal is, volgt uit de stookuren van dezelfde dag of van de dagen eromheen.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from statistics import median

# Zo lang moet de thermostaat in een uur te volgen zijn geweest.
GEZIEN_S = 3300
# Korter verwarmen dan dit valt weg in de afronding van de meter.
KORT_S = 120
# Zoveel stookuren zijn nodig om het normale verbruik te kennen.
STOOKUREN = 6
DAGEN = 30
# Tot die er zijn: GJ per seconde, uit stookuren in een woning zonder tapwater.
START_TEMPO = 0.052 / 3600


@dataclass(slots=True)
class Deel:
    tapwater: float = 0.0
    verwarming: float = 0.0
    geschat: bool = False


def verwarmtijd(
    standen: Iterable[tuple[float, bool | None]], van: int, tot: int
) -> dict[int, tuple[float, float]]:
    """Begin van het uur → (seconden te volgen, seconden verwarmd).

    `standen` zijn wisselingen op volgorde: tijd en verwarmt ja, nee of
    onbekend. Uren waarin niets te volgen was, ontbreken.
    """
    uit: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
    rij = [*standen, (float(tot), None)]
    for (a, aan), (b, _) in zip(rij, rij[1:], strict=False):
        if aan is None:
            continue
        a, b = max(a, van), min(b, tot)
        while a < b:
            uur = int(a // 3600) * 3600
            eind = min(b, uur + 3600)
            uit[uur][0] += eind - a
            if aan:
                uit[uur][1] += eind - a
            a = eind
    return {u: (round(g, 1), round(s, 1)) for u, (g, s) in uit.items()}


def splits(
    uren: Iterable[tuple[int, float]],
    stook: Mapping[int, tuple[float, float]],
    tz: tzinfo,
) -> dict[int, Deel]:
    """Begin van het uur → verdeling. Uren die niet te splitsen zijn, ontbreken."""
    if not stook:
        return {}
    per_dag: dict[date, list[tuple[int, float]]] = defaultdict(list)
    for ts, gj in uren:
        per_dag[datetime.fromtimestamp(ts, tz).date()].append((ts, gj))

    uit: dict[int, Deel] = {}
    gemengd: dict[date, list[tuple[int, float, float]]] = defaultdict(list)
    for d, rij in per_dag.items():
        if len(rij) < 2:  # een dagtotaal, geen uur
            continue
        for ts, gj in rij:
            gezien, aan = stook.get(ts, (0.0, 0.0))
            if gezien < GEZIEN_S:
                continue
            if aan < KORT_S:
                uit[ts] = Deel(tapwater=gj)
            else:
                gemengd[d].append((ts, gj, aan))

    tempos = {d: [gj / aan for _, gj, aan in rij] for d, rij in gemengd.items()}
    for d, rij in gemengd.items():
        dichtbij: list[float] = []
        for afstand, ander in sorted((abs((x - d).days), x) for x in tempos):
            if len(dichtbij) >= STOOKUREN or afstand > DAGEN:
                break
            dichtbij += tempos[ander]
        tempo = median(dichtbij) if len(dichtbij) >= STOOKUREN else START_TEMPO
        for ts, gj, aan in rij:
            warm = min(gj, aan * tempo)
            uit[ts] = Deel(gj - warm, warm, gj > 0)
    return uit


def per_dag(delen: Mapping[int, Deel], tz: tzinfo) -> dict[date, Deel]:
    uit: dict[date, Deel] = {}
    for ts, deel in delen.items():
        d = uit.setdefault(datetime.fromtimestamp(ts, tz).date(), Deel())
        d.tapwater += deel.tapwater
        d.verwarming += deel.verwarming
        d.geschat |= deel.geschat
    return uit

"""De echte standen van een Envoy uit 2026, per minuut nagespeeld."""

import json
from pathlib import Path
import random

import pytest

from custom_components.energiepilot.kern.controle import (
    OVERLOOP_KWH,
    Meterstaat,
    verwerk,
)
from custom_components.energiepilot.kern.meten import daglicht, verdeel

REEKSEN = json.loads(
    (Path(__file__).parent.parent / "gegevens" / "envoy_2026.json").read_text()
)


def minuten(reeks, zaad):
    """Lineair binnen het uur; de teller loopt over op een willekeurig moment."""
    r = random.Random(zaad)
    t, s = reeks["eerste"], reeks["standen"]
    yield t, s[0]
    for a, b in zip(s, s[1:], strict=False):
        n = 0
        while b + n * OVERLOOP_KWH < a - 1:
            n += 1
        d = b + n * OVERLOOP_KWH - a
        momenten = sorted(r.randrange(1, 60) for _ in range(n))
        for m in range(1, 61):
            if d > 10:  # de inhaalsprong van mei komt in één keer
                stand = b if m > 30 else a
            else:
                af = sum(m >= x for x in momenten)
                stand = a + d * m / 60 - af * OVERLOOP_KWH
            yield t + m * 60, round(stand, 3)
        t += 3600


def echt(reeks) -> float:
    s = reeks["standen"]
    d = [b - a for a, b in zip(s, s[1:], strict=False)]
    return sum(x + round(-x / OVERLOOP_KWH) * OVERLOOP_KWH if x < -1 else x for x in d)


@pytest.mark.parametrize("stap", [1, 5])
@pytest.mark.parametrize("herstart", [False, True])
@pytest.mark.parametrize("zaad", range(5))
@pytest.mark.parametrize("nr", range(len(REEKSEN)))
def test_naspelen(nr, zaad, herstart, stap) -> None:
    reeks = REEKSEN[nr]
    s = Meterstaat()
    blokken: dict[int, float] = {}
    redenen = []
    licht = daglicht(52, 5)
    r = random.Random(zaad)
    uit_tot = 0
    for i, (t, stand) in enumerate(minuten(reeks, zaad)):
        if herstart and r.random() < 0.01:
            uit_tot = t + r.randrange(60, 1200)
        if i % stap or t < uit_tot:
            continue
        uit = verwerk(s, t, stand, 4.0)
        for b, x in verdeel(uit, gewicht=licht).items():
            assert x.kwh >= 0
            blokken[b] = blokken.get(b, 0) + x.kwh
        redenen += [a.reden for a in uit.afwijkingen]
    assert max(blokken.values()) <= 4.0 / 4 * 1.35
    laatste = reeks["standen"][-1] - s.stand if herstart else 0
    assert sum(blokken.values()) == pytest.approx(echt(reeks) - laatste, abs=0.3)
    assert set(redenen) <= {"overloop", "inhaal"}
    assert redenen

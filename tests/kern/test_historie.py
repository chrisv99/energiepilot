"""Uurstanden omrekenen, met de echte Envoy-standen en aansluiting op live."""

import json
from pathlib import Path

import pytest

from custom_components.energiepilot.kern.controle import OVERLOOP_KWH
from custom_components.energiepilot.kern.historie import herzien, reken, stilgevallen
from custom_components.energiepilot.kern.meten import daglicht

REEKSEN = json.loads(
    (Path(__file__).parent.parent / "gegevens" / "envoy_2026.json").read_text()
)
T0 = 1_780_002_000 // 3600 * 3600


def rijen(r):
    return [(r["eerste"] + i * 3600, s) for i, s in enumerate(r["standen"])]


def echt(s) -> float:
    d = [b - a for a, b in zip(s, s[1:], strict=False)]
    return sum(x + round(-x / OVERLOOP_KWH) * OVERLOOP_KWH if x < -1 else x for x in d)


@pytest.mark.parametrize("kw", [4.0, 10.0])
@pytest.mark.parametrize("nr", range(len(REEKSEN)))
def test_envoy_per_uur(nr, kw) -> None:
    r = rijen(REEKSEN[nr])
    h = reken(r, r[-1], kw, gewicht=daglicht(52, 5))
    assert sum(b.kwh for b in h.uren.values()) == pytest.approx(
        echt(REEKSEN[nr]["standen"]), abs=0.01
    )
    assert all(0 <= b.kwh <= 5 for b in h.uren.values())
    assert {a.reden for a in h.afwijkingen} <= {"overloop", "inhaal"}
    assert h.afwijkingen
    assert not h.kwartieren


def test_mei_wordt_over_daglicht_verdeeld() -> None:
    r = next(rijen(x) for x in REEKSEN if len(x["standen"]) == 130)
    h = reken(r, r[-1], 4.0, gewicht=daglicht(52, 5))
    gemist = [b for b in h.uren.values() if b.geschat and b.kwh > 0]
    assert sum(b.kwh for b in gemist) == pytest.approx(84.5, abs=1)
    assert len(gemist) > 50


def test_naad_sluit_aan() -> None:
    r = [(T0 + i * 3600, 100.0 + i) for i in range(5)]
    naad = (T0 + 4 * 3600 + 2100, 104.7)
    h = reken([*r, (T0 + 5 * 3600, 105.2)], naad, 10)
    assert (h.eerste, h.grens) == (T0, T0 + 4 * 3600)
    assert sum(b.kwh for b in h.uren.values()) == pytest.approx(4)
    assert sorted(h.kwartieren) == [T0 + 4 * 3600 + i * 900 for i in range(3)]
    assert sum(b.kwh for b in h.kwartieren.values()) == pytest.approx(0.7)
    assert not reken(r, naad, 10, met_naad=False).kwartieren
    assert reken(r, (T0 - 60, 99), 10) is None


def test_home_assistant_stond_uit() -> None:
    net = [(T0 + i * 3600, s) for i, s in enumerate((10, 11, 11, 11, 14, 15))]
    # Dit apparaat was in dezelfde tijd ook echt uren uit.
    app = [(T0 + i * 3600, s) for i, s in enumerate((5, 5, 5, 5, 5, 6))]
    stil = stilgevallen([net, app], net)
    assert stil == {T0 + 2 * 3600, T0 + 3 * 3600}
    h = reken(net, net[-1], 10, stil=stil)
    assert [b.kwh for _, b in sorted(h.uren.items())] == pytest.approx([1, 1, 1, 1, 1])
    a = reken(app, app[-1], 10, stil=stil)
    assert a.uren[T0 + 4 * 3600].kwh == pytest.approx(1)


def test_herzien() -> None:
    nul = [(T0 + i * 300, 0.0) for i in range(12)]
    vol = [(t, 0.0 if i < 4 else 1.5) for i, (t, _) in enumerate(nul)]
    assert herzien(nul, nul) is None
    # Bij de sprong zelf telt de buurman nog mee.
    assert herzien(nul, vol) == 5
    # Een meter die net op de grens verspringt, of een enkele uitschieter.
    assert (
        herzien(vol[1:], [(t, vol[max(i - 1, 0)][1]) for i, (t, _) in enumerate(vol)])
        is None
    )
    assert herzien([], vol) is None

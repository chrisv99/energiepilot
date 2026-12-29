"""Meterstanden met uitschieters, sprongen, stilstand en herstarts."""

import json

import pytest

from custom_components.energiepilot.kern.controle import (
    OVERLOOP_KWH,
    Meterstaat,
    verwerk,
)
from custom_components.energiepilot.kern.meten import verdeel

T0 = 1_780_000_200  # begin van een kwartier


class Meter:
    def __init__(self, max_kw: float = 4.0) -> None:
        self.s = Meterstaat()
        self.kw = max_kw
        self.blokken: dict[int, float] = {}
        self.geschat: set[int] = set()
        self.gedekt: dict[int, float] = {}
        self.afwijkingen = []

    def meet(self, ts, stand, vermogen=None) -> None:
        # Altijd via JSON, zoals bij een herstart na elke meting.
        self.s = Meterstaat.uit_dict(json.loads(json.dumps(self.s.naar_dict())))
        uit = verwerk(self.s, ts, stand, self.kw, vermogen)
        for b, x in verdeel(uit).items():
            assert x.kwh >= 0
            self.blokken[b] = self.blokken.get(b, 0) + x.kwh
            self.gedekt[b] = self.gedekt.get(b, 0) + x.gedekt_s
            if x.geschat:
                self.geschat.add(b)
        self.afwijkingen += uit.afwijkingen

    def loop(self, van, tot, functie, stap=60) -> None:
        for t in range(int(van), int(tot) + 1, stap):
            self.meet(t, functie(t))

    @property
    def totaal(self) -> float:
        return sum(self.blokken.values())

    @property
    def redenen(self) -> list[str]:
        return [a.reden for a in self.afwijkingen]


def recht(t):  # 2 kW vanaf 1000 kWh
    return 1000 + 2 * (t - T0) / 3600


def test_gewoon_kwartier() -> None:
    m = Meter()
    m.loop(T0, T0 + 3600, recht)
    assert [m.blokken[T0 + i * 900] for i in range(4)] == pytest.approx([0.5] * 4)
    assert m.gedekt[T0] == pytest.approx(900)
    assert not m.geschat
    assert not m.afwijkingen


@pytest.mark.parametrize("uit", [(890, 910), (900, 960), (780, 899), (850, 4000)])
def test_herstart_rond_kwartiergrens(uit) -> None:
    m = Meter()
    for t in range(T0, T0 + 7201, 60):
        s = t - T0
        m.meet(t, None if uit[0] <= s <= uit[1] else recht(t))
    assert m.totaal == pytest.approx(4)
    assert all(v == pytest.approx(0.5) for v in m.blokken.values() if v)


def test_storing_van_uren() -> None:
    m = Meter()
    m.loop(T0, T0 + 600, recht)
    m.loop(T0 + 6 * 3600, T0 + 7 * 3600, recht)
    assert m.totaal == pytest.approx(14)
    assert T0 + 7200 in m.geschat
    assert not m.afwijkingen


def test_tijdelijke_nul_en_negatief() -> None:
    m = Meter()
    m.loop(T0, T0 + 3600, lambda t: 0 if 1000 < t - T0 < 3000 else recht(t))
    m.meet(T0 + 3601, -5)
    m.meet(T0 + 3602, float("nan"))
    assert m.totaal == pytest.approx(2)
    assert not m.afwijkingen


@pytest.mark.parametrize("sprong", [500, -500, 30, -30])
@pytest.mark.parametrize("duur", [60, 600, 1800])
def test_uitschieter(sprong, duur) -> None:
    """Ook als hij zo lang duurt dat hij eerst voor waar is aangenomen."""
    m = Meter()
    m.loop(
        T0,
        T0 + 7200,
        lambda t: recht(t) + (sprong if 1800 <= t - T0 < 1800 + duur else 0),
    )
    assert m.totaal == pytest.approx(4, abs=0.1)
    assert m.afwijkingen


def test_vervangen_meter() -> None:
    m = Meter()
    m.loop(T0, T0 + 3600, recht)
    m.loop(T0 + 3660, T0 + 10800, lambda t: 12 + 2 * (t - T0 - 3600) / 3600)
    assert m.totaal == pytest.approx(6, abs=0.1)
    assert m.redenen == ["niveau"]


def test_overloop_tijdens_herstart() -> None:
    m = Meter()
    m.loop(T0, T0 + 1800, recht)
    m.loop(T0 + 5400, T0 + 10800, lambda t: recht(t) + 1000 - OVERLOOP_KWH)
    assert m.redenen == ["niveau"]  # 1000 hoger dan verwacht: geen overloop
    m = Meter()
    m.loop(T0, T0 + 1800, lambda t: recht(t) + 1000)
    m.loop(T0 + 5400, T0 + 10800, lambda t: recht(t) + 1000 - OVERLOOP_KWH)
    assert m.redenen == ["overloop"]
    assert m.totaal == pytest.approx(6, abs=0.01)


@pytest.mark.parametrize("geval", ["overloop", "stilstand", "niveau"])
def test_vermogen_telt_nooit_mee(geval) -> None:
    """Welk vermogen de sensor ook meldt, de opwek komt alleen van de teller."""

    def stand(s):
        if geval == "overloop":
            return 3000 + 2 * s / 3600 - (OVERLOOP_KWH if s >= 7200 else 0)
        if geval == "stilstand":
            return 3000 + 2 * (s if s < 3600 or s >= 14400 else 3600) / 3600
        return 3000 + 2 * s / 3600 - (700 if s >= 7200 else 0)

    uitkomsten = []
    for w in (None, 0, 2000, 3900, 1e6, -500):
        m = Meter()
        for s in range(0, 6 * 3600 + 1, 60):
            m.meet(T0 + s, stand(s), w)
        assert m.totaal == pytest.approx(12, abs=0.1)
        uitkomsten.append((m.blokken, m.geschat, m.afwijkingen))
    assert all(u == uitkomsten[0] for u in uitkomsten)


def test_traag_bijgewerkte_sensor() -> None:
    m = Meter()
    m.loop(T0, T0 + 7200, lambda t: recht(T0 + (t - T0) // 300 * 300))
    assert m.totaal == pytest.approx(4)
    assert not m.afwijkingen
    assert m.blokken[T0 + 900] == pytest.approx(0.5, abs=0.02)

"""Warmte splitsen in verwarming en tapwater."""

from datetime import UTC, date, datetime

import pytest

from custom_components.energiepilot.kern import kosten as k
from custom_components.energiepilot.kern.tapwater import per_dag, splits, verwarmtijd

T0 = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp())
U = 3600


def dag(minuten: list[int], tap: dict[int, float], n=0, tempo=0.001):
    """Uren met `minuten` verwarmen (tempo in GJ per minuut) en tapwater per uur."""
    uren = [
        (T0 + n * 86400 + i * U, m * tempo + tap.get(i, 0))
        for i, m in enumerate(minuten)
    ]
    stook = {ts: (3600.0, m * 60.0) for (ts, _), m in zip(uren, minuten, strict=True)}
    return uren, stook


def test_verwarmtijd_over_uren():
    r = verwarmtijd(
        [
            (T0 - 50, False),
            (T0 + 3000, True),
            (T0 + 4200, False),
            (T0 + 9000, None),
            (T0 + 10000, True),
        ],
        T0,
        T0 + 4 * U,
    )
    assert r == {
        T0: (3600, 600),
        T0 + U: (3600, 600),
        T0 + 2 * U: (1800 + 800, 800),
        T0 + 3 * U: (3600, 3600),
    }


def test_verwarmtijd_zonder_gegevens():
    assert verwarmtijd([], T0, T0 + U) == {}
    # Pas halverwege bekend: het uur telt voor de helft.
    assert verwarmtijd([(T0 + 1800, False)], T0, T0 + U) == {T0: (1800, 0)}


def test_niet_verwarmd_is_tapwater():
    uren, stook = dag([0] * 24, {7: 0.02, 20: 0.01})
    r = per_dag(splits(uren, stook, UTC), UTC)[date(2026, 12, 1)]
    assert r.tapwater == pytest.approx(0.03) and r.verwarming == 0 and not r.geschat


def test_beide_tegelijk():
    uren, stook = dag([0] * 6 + [20] * 10 + [0] * 8, {8: 0.022, 20: 0.01})
    r = splits(uren, stook, UTC)
    assert r[T0 + 8 * U].tapwater == pytest.approx(0.022)
    assert r[T0 + 8 * U].verwarming == pytest.approx(0.020) and r[T0 + 8 * U].geschat
    assert not r[T0 + 20 * U].geschat
    d = per_dag(r, UTC)[date(2026, 12, 1)]
    assert d.tapwater == pytest.approx(0.032) and d.verwarming == pytest.approx(0.2)


def test_tempo_van_de_dag_zelf():
    a, sa = dag([10] * 24, {}, 0, 0.0007)
    b, sb = dag([10] * 24, {}, 1, 0.0010)
    d = per_dag(splits(a + b, sa | sb, UTC), UTC)
    assert all(x.tapwater == pytest.approx(0) for x in d.values())


def test_weinig_stookuren_leert_van_dagen_eromheen():
    a, sa = dag([10] * 24, {})
    b, sb = dag([0] * 12 + [10] + [0] * 11, {12: 0.01}, 3)
    r = splits(a + b, sa | sb, UTC)
    assert r[b[12][0]].tapwater == pytest.approx(0.01)
    # Zonder voorbeeld, of te lang geleden: de startwaarde.
    assert splits(b, sb, UTC)[b[12][0]].verwarming == pytest.approx(0.052 / 6)
    b, sb = dag([0] * 12 + [10] + [0] * 11, {}, 40)
    assert splits(a + b, sa | sb, UTC)[b[12][0]].verwarming == pytest.approx(0.052 / 6)


def test_heel_kort_verwarmen_telt_niet():
    uren, stook = dag([0] * 24, {12: 0.01})
    stook[T0 + 12 * U] = (3600.0, 48.0)
    assert splits(uren, stook, UTC)[T0 + 12 * U].tapwater == pytest.approx(0.01)


def test_onbekend_blijft_ongesplitst():
    uren, stook = dag([0] * 24, {i: 0.01 for i in range(24)})
    assert splits(uren, {}, UTC) == {}
    stook[T0] = (1800.0, 0.0)
    del stook[T0 + U]
    r = splits(uren, stook, UTC)
    assert T0 not in r and T0 + U not in r and len(r) == 22
    # Een dagtotaal zegt niets over een uur.
    assert splits([(T0, 0.3)], {T0: (3600.0, 0.0)}, UTC) == {}


def test_kosten_tellen_op():
    uren, stook = dag([0] * 6 + [20] * 10 + [0] * 8, {8: 0.022, 20: 0.01})
    del stook[T0 + 20 * U]
    rijen = [(ts, gj, gj * 40, 0.07) for ts, gj in uren]
    bron = k.warmte_van_bron(rijen, UTC)
    d = date(2026, 12, 1)
    delen = per_dag(splits(uren, stook, UTC), UTC)
    warm = k.warmte_per_dag([], {}, bron)
    g = [T0, T0 + 86400]
    v = k.warmte(warm, g, [d], [], UTC, bron, delen)[0]
    s = v["splitsing"]
    assert s["rest"] == {"gj": 0.01, "kosten": 0.4} and s["geschat"]
    assert s["verwarming"]["gj"] == pytest.approx(0.2)
    posten = [s[x] for x in ("tapwater", "verwarming", "rest")]
    assert sum(p["gj"] for p in posten) == pytest.approx(v["gj"])
    assert sum(p["kosten"] for p in posten) == pytest.approx(v["verbruik"], abs=1e-3)
    assert k.warmte(warm, g, [d], [], UTC, bron)[0]["splitsing"] is None

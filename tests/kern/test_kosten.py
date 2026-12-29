from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.energiepilot.kern import kosten as k

TZ = ZoneInfo("Europe/Amsterdam")


def ts(x):
    return int(datetime.fromisoformat(x).replace(tzinfo=TZ).timestamp())


def tarief(van="2026-01-01", tot=None, soort="stroom", id_=None, **g):
    if soort == "stroom":
        g = {"vorm": "vast", "prijs": 0.30, "vergoeding": 0.05, **g}
    else:
        g = {"prijs_per_gj": 40, **g}
    t = {"id": id_, "soort": soort, "naam": "t", "van": van, "tot": tot, "gegevens": g}
    return k.controleer_tarief(t, [])


def reken(tarieven, w, wanneer="2027-03-03T12:00", delen=None, markt=(), dagen=()):
    g = [ts("2027-03-03T00:00"), ts("2027-03-04T00:00")]
    if wanneer < "2027":
        g = [ts("2026-03-03T00:00"), ts("2026-03-04T00:00")]
    return k.stroom(
        {(ts(wanneer), 900): w}, g, dagen, tarieven, k.Markt(markt), delen or {}, TZ
    )[0]


def test_vast_tarief_en_batterij():
    r = reken([tarief()], {"net_in": 1, "ontladen": 2, "apparaat:Airco": 1})
    assert r["totaal"] == pytest.approx(0.30)
    assert r["zonder"] == pytest.approx(0.90)
    assert r["bespaard"] == pytest.approx(0.60)
    assert r["apparaten"] == {"apparaat:Airco": pytest.approx(0.30)}
    assert r["prijs"] == pytest.approx(0.30)


def test_achteraf_wijzigen_verandert_alleen_het_bedrag():
    w = {"net_in": 2}
    assert reken([tarief(prijs=0.5)], w)["totaal"] == 1.0
    assert reken([tarief(prijs=0.1)], w)["totaal"] == pytest.approx(0.2)


def test_salderen_stopt_in_2027():
    t = [tarief(salderen=True, terugleverkosten=0.01)]
    w = {"net_uit": 1}
    assert reken(t, w, "2026-03-03T12:00")["totaal"] == pytest.approx(-0.29)
    assert reken(t, w)["totaal"] == pytest.approx(-0.04)


def test_salderen_met_overschot():
    t = [tarief(salderen=True, contractstart="01-03")]
    r = reken(t, {"net_uit": 1}, "2026-03-03T12:00", {date(2026, 3, 1): (0.5, 0.5)})
    assert r["totaal"] == pytest.approx(-(0.5 * 0.30 + 0.5 * 0.05))
    assert k.contractjaar(t, date(2026, 2, 1)) == (date(2025, 3, 1), date(2026, 3, 1))
    assert k.saldeerdeel(10, 40) == 0.25
    assert k.saldeerdeel(10, 0) == 1


@pytest.mark.parametrize(
    ("wanneer", "dal"),
    [
        ("2026-03-03T12:00", False),
        ("2026-03-03T06:45", True),
        ("2026-03-03T23:00", True),
        ("2026-03-07T12:00", True),
        ("2026-04-06T12:00", True),  # tweede paasdag
        ("2026-04-27T12:00", True),
    ],
)
def test_dal(wanneer, dal):
    assert k.is_dal(datetime.fromisoformat(wanneer).replace(tzinfo=TZ), 23) is dal


def test_dynamisch_en_zonder_prijs():
    t = [tarief(vorm="dynamisch", opslag=0.02, energiebelasting=0.1, btw=21)]
    markt = [(ts("2027-03-03T12:00"), 900, 0.08)]
    r = reken(t, {"net_in": 1, "net_uit": 1}, markt=markt)
    assert r["inkoop"] == pytest.approx(0.242)
    assert r["teruglevering"] == pytest.approx(-0.13)
    assert reken(t, {"net_in": 1}) == {"zonder_prijs": 1}
    assert reken([], {"net_in": 1}) == {"zonder_prijs": 1}


def test_vaste_kosten_per_dag():
    r = reken([tarief(vast_per_maand=30)], {"net_in": 0}, dagen=[date(2027, 3, 3)])
    assert r["vast"] == pytest.approx(30 * 12 / 365, abs=1e-4)


def test_overlap_en_fouten():
    a = tarief(id_=1)
    with pytest.raises(k.Fout, match="Overlapt"):
        k.controleer_tarief({**a, "id": None, "van": "2026-06-01"}, [a])
    k.controleer_tarief(a, [a])  # zichzelf wijzigen mag
    with pytest.raises(k.Fout, match="prijs"):
        tarief(prijs="")
    with pytest.raises(k.Fout, match="einddatum"):
        tarief(tot="2025-01-01")
    assert tarief(prijs="0,25")["gegevens"]["prijs"] == 0.25


def test_warmte_uit_standen_en_maanden():
    d = k.warmte_per_dag(
        [
            ("2026-01-01", 10, False),
            ("2026-02-01", 13.1, False),
            ("2026-02-15", 14.5, False),
        ],
        {"2026-03": 3.1},
    )
    assert d[date(2026, 1, 5)] == (pytest.approx(0.1), False)
    assert d[date(2026, 2, 1)] == (pytest.approx(0.1), True)
    assert d[date(2026, 3, 31)] == (pytest.approx(0.1), False)
    dagen = [date(2026, 1, 1) + timedelta(days=i) for i in range(31)]
    r = k.warmte(
        d,
        [ts("2026-01-01T00:00"), ts("2026-02-01T00:00")],
        dagen,
        [tarief(soort="warmte", vast_per_maand=20)],
        TZ,
    )[0]
    assert r["gj"] == pytest.approx(3.1)
    assert r["verbruik"] == pytest.approx(124)
    assert r["vast"] == pytest.approx(31 * 20 * 12 / 365, abs=1e-3)


def test_nieuwe_warmtemeter_telt_niet():
    d = k.warmte_per_dag([("2026-01-01", 90, False), ("2026-02-01", 2, True)], {})
    assert d == {}


def test_salderen_begint_met_het_contract():
    """Verbruik van voor het contract telt niet mee."""
    t = [tarief("2026-07-27", "2026-12-31", salderen=True)]
    jaar = (date(2026, 7, 27), date(2027, 1, 1))
    assert k.contractjaar(t, date(2026, 7, 27)) == jaar
    assert k.contractjaar(t, date(2026, 12, 31)) == jaar
    assert k.contractjaar(t, date(2026, 7, 26)) is None
    # Een oud bewaard veld doet er niet meer toe.
    t[0]["gegevens"]["jaarstart"] = "01-01"
    assert k.contractjaar(t, date(2026, 8, 1)) == jaar


def test_salderen_over_prijswijziging_en_overstap():
    een = tarief("2025-03-10", "2025-06-30", salderen=True)
    twee = tarief("2025-07-01", "2025-11-30", salderen=True, contractstart="10-3")
    nieuw = tarief("2025-12-01", None, salderen=True)
    t = [een, twee, nieuw]
    oud = (date(2025, 3, 10), date(2025, 12, 1))
    assert k.contractjaar(t, date(2025, 4, 1)) == oud
    assert k.contractjaar(t, date(2025, 8, 1)) == oud
    assert k.contractjaar(t, date(2026, 1, 5)) == (date(2025, 12, 1), date(2026, 12, 1))
    assert k.contractjaar(t, date(2026, 12, 5)) == (date(2026, 12, 1), date(2027, 1, 1))


def test_onmogelijke_invoer_geweigerd():
    with pytest.raises(k.Fout):
        tarief(vast_per_maand=5202)
    with pytest.raises(k.Fout):
        tarief(salderen=True, contractstart="07-27")


def test_contract_langer_dan_een_jaar():
    een = tarief("2024-03-10", "2025-06-30", salderen=True)
    twee = tarief("2025-07-01", None, salderen=True, contractstart="10-03")
    jaar = (date(2025, 3, 10), date(2026, 3, 10))
    assert k.contractjaar([een, twee], date(2025, 4, 1)) == jaar
    assert k.contractjaar([een, twee], date(2025, 8, 1)) == jaar


@pytest.mark.parametrize(
    "vorm", [{}, {"vorm": "dynamisch", "opslag": 0, "energiebelasting": 0, "btw": 0}]
)
def test_vermindering_per_dag(vorm):
    t = [tarief(vast_per_maand=36.5, vermindering_per_jaar="-730,00", **vorm)]
    r = reken(t, {}, dagen=[date(2027, 3, 3)], markt=[(ts("2027-03-03T12:00"), 900, 1)])
    assert r["vast"] == pytest.approx(1.2)
    assert r["vermindering"] == pytest.approx(2.0)
    assert r["totaal"] == pytest.approx(-0.8)
    # Een tarief van voor dit veld blijft werken.
    del t[0]["gegevens"]["vermindering_per_jaar"]
    assert k.vast_per_dag(t, date(2027, 3, 3)) == (pytest.approx(1.2), 0.0)

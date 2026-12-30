from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.energiepilot.kern import kosten as k
from custom_components.energiepilot.kern.meten import zon_op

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


HALF = {date(2026, 3, 1): ({"enkel": k.Saldo(0.5, 0.5)}, {})}


def test_salderen_met_overschot():
    t = [tarief(salderen=True, contractstart="01-03")]
    r = reken(t, {"net_uit": 1}, "2026-03-03T12:00", HALF)
    assert r["totaal"] == pytest.approx(-(0.5 * 0.30 + 0.5 * 0.05))
    assert k.contractjaar(t, date(2026, 2, 1)) == (date(2025, 3, 1), date(2026, 3, 1))
    # Eén tarief: er is geen ander tarief om het overschot van af te trekken.
    saldo = k.verdeel_saldo({"enkel": 10}, {"enkel": 40})
    assert saldo == {"enkel": k.Saldo(0.25, 0.75)}
    assert k.verdeel_saldo({"enkel": 10}, {"enkel": 0}) == {}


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


def test_zon_op_volgt_opkomst_en_ondergang():
    zon = zon_op(52, 5)
    for tijd, op in (
        ("2026-12-30T08:30", False),
        ("2026-12-30T09:15", True),
        ("2026-12-30T16:15", True),
        ("2026-12-30T17:00", False),
        ("2027-06-21T05:00", False),
        ("2027-06-21T05:45", True),
        ("2027-06-21T21:45", True),
        ("2027-06-21T22:30", False),
    ):
        assert zon(ts(tijd)) is op, tijd


@pytest.mark.parametrize(
    "wanneer, kaal, verwacht",
    [
        ("2027-03-03T12:00", 0.08, 0.11),  # overdag: 10% over prijs plus opslag
        ("2027-03-03T03:00", 0.08, 0.10),  # 's nachts niets extra
        ("2027-03-03T12:00", -0.05, -0.03),  # een negatief bedrag krijgt niets
    ],
)
def test_zonnebonus(wanneer, kaal, verwacht):
    t = [
        tarief(
            vorm="dynamisch",
            opslag=0,
            energiebelasting=0,
            btw=0,
            vergoeding=0.02,
            zonnebonus=10,
        )
    ]
    markt = k.Markt([(ts(wanneer), 900, kaal)], zon_op(52, 5))
    p = k.prijs_op(t, markt, ts(wanneer), 900, TZ)
    assert p.vergoeding == pytest.approx(verwacht)
    assert p.inkoop == pytest.approx(kaal)


def test_zonnebonus_is_optioneel():
    g = {"vorm": "dynamisch", "opslag": 0, "energiebelasting": 0, "btw": 0}
    assert "zonnebonus" not in tarief(**g, zonnebonus="")["gegevens"]
    assert tarief(**g, zonnebonus="12,5")["gegevens"]["zonnebonus"] == 12.5
    with pytest.raises(k.Fout, match="zonnebonus"):
        tarief(**g, zonnebonus=1000)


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


def nota(tarieven, blokken, dag="2026-06-01", tot="2026-12-31"):
    """Totaal over een heel contractjaar, zoals op een jaarnota."""
    begin, _ = k.contractjaar(tarieven, date.fromisoformat(dag))
    w = {(ts(t), 900): {"net_in": i, "net_uit": u} for t, i, u in blokken}
    saldi = {begin: k.saldering(w, tarieven, TZ)}
    g = [ts("2026-01-01T00:00"), ts("2027-01-01T00:00")]
    return k.stroom(w, g, [], tarieven, k.Markt(), saldi, TZ)[0]["totaal"]


NORMAAL, DAL = "2026-06-02T12:00", "2026-06-02T02:00"


def dubbel(**g):
    g = {"prijs_normaal": 0.30, "prijs_dal": 0.20, "salderen": True, **g}
    return tarief(vorm="dubbel", **g)


@pytest.mark.parametrize(
    ("normaal", "dal", "bedrag"),
    [
        # Alles valt weg binnen het eigen tarief.
        ((200, 100), (100, 50), 100 * 0.30 + 50 * 0.20),
        # Een overschot gaat van de afname in het andere tarief af, maar telt
        # tegen de prijs van het eigen tarief.
        ((100, 300), (250, 0), 250 * 0.20 - 200 * 0.30),
        ((250, 0), (100, 300), 250 * 0.30 - 200 * 0.20),
        # 150 meer teruggeleverd dan afgenomen: daarvoor geldt de vergoeding.
        ((100, 200), (100, 150), -150 * 0.05),
        ((100, 300), (150, 100), 50 * 0.20 - 50 * 0.30 - 150 * 0.05),
    ],
)
def test_dubbeltarief_streept_tarieven_tegen_elkaar_weg(normaal, dal, bedrag):
    blokken = [(NORMAAL, *normaal), (DAL, *dal)]
    assert nota([dubbel()], blokken) == pytest.approx(bedrag)
    # Terugleverkosten gelden voor alles wat er is teruggeleverd.
    r = nota([dubbel(terugleverkosten=0.01)], blokken)
    assert r == pytest.approx(bedrag + (normaal[1] + dal[1]) * 0.01)


def test_dubbeltarief_zoals_op_de_jaarnota():
    """Leveringstarief per tarief na salderen, energiebelasting over het saldo."""
    lever_normaal, lever_dal, belasting = 0.16, 0.12, 0.12
    t = dubbel(prijs_normaal=lever_normaal + belasting, prijs_dal=lever_dal + belasting)
    r = nota([t], [(NORMAAL, 1700, 2400), (DAL, 1900, 1000)])
    assert r == pytest.approx(-700 * lever_normaal + 900 * lever_dal + 200 * belasting)


ZOMER = {"begin": "1-4", "eind": "30-9"}
SEIZOEN = [
    {**ZOMER, "dagen": "weekend_feest", "van": "12:00", "tot": "16:00", "prijs": 0.12},
    {**ZOMER, "dagen": "week", "van": "12:00", "tot": "16:00", "prijs": 0.18},
    {**ZOMER, "dagen": "alle", "van": "00:00", "tot": "24:00", "prijs": 0.29},
    {"dagen": "alle", "van": "12:00", "tot": "16:00", "prijs": "0,26"},
    {"dagen": "alle", "van": "01:00", "tot": "06:00", "prijs": 0.24},
]


def seizoen(**g):
    return tarief(vorm="blokken", prijs=0.32, blokken=SEIZOEN, **g)


@pytest.mark.parametrize(
    ("wanneer", "prijs"),
    [
        ("2026-06-06T12:00", 0.12),  # zaterdag
        ("2026-05-25T15:45", 0.12),  # tweede pinksterdag
        ("2026-06-02T12:00", 0.18),
        ("2026-06-02T16:00", 0.29),
        ("2026-06-02T02:00", 0.29),
        ("2026-04-01T00:00", 0.29),
        ("2026-03-31T23:45", 0.32),
        ("2026-09-30T23:45", 0.29),
        ("2026-10-01T00:00", 0.32),
        ("2026-12-05T12:00", 0.26),
        ("2026-12-05T01:00", 0.24),
        ("2026-12-05T06:00", 0.32),
    ],
)
def test_seizoenstarief(wanneer, prijs):
    p = k.prijs_op([seizoen()], k.Markt(), ts(wanneer), 900, TZ)
    assert p.inkoop == prijs


def test_blok_over_middernacht_en_jaarwisseling():
    b = {"begin": "01-10", "eind": "31-03", "van": "23:00", "tot": "07:00"}
    b |= {"prijs": 0.1, "terugleverkosten": 0}
    t = [tarief(vorm="blokken", blokken=[b], terugleverkosten=0.02)]
    for wanneer, raak in (
        ("2026-12-31T23:00", True),
        ("2026-01-01T06:45", True),
        ("2026-01-01T07:00", False),
        ("2026-07-01T23:30", False),
    ):
        p = k.prijs_op(t, k.Markt(), ts(wanneer), 900, TZ)
        assert (p.inkoop, p.kosten) == ((0.1, 0) if raak else (0.3, 0.02))


def test_salderen_overschot_telt_tegen_eigen_tijdblok():
    """Overschot in de zomermiddag valt weg tegen de prijs van die middag."""
    b = [("2026-06-02T12:00", 0, 100), ("2026-06-02T18:00", 100, 0)]
    b += [("2026-12-02T18:00", 300, 0)]
    r = nota([seizoen(salderen=True)], b)
    assert r == pytest.approx(100 * 0.29 + 300 * 0.32 - 100 * 0.18)


@pytest.mark.parametrize(
    "fout",
    [
        {"van": "12:10"},
        {"tot": "25:00"},
        {"van": ""},
        {"prijs": ""},
        {"dagen": "ooit"},
        {"begin": "01-04"},
        {"begin": "31-02", "eind": "01-04"},
    ],
)
def test_onjuist_tijdblok_geweigerd(fout):
    with pytest.raises(k.Fout):
        b = {"van": "1:00", "tot": "6:00", "prijs": 1} | fout
        tarief(vorm="blokken", blokken=[b])
    with pytest.raises(k.Fout, match="minstens"):
        tarief(vorm="blokken", blokken=[])


def test_warmte_van_bron_gaat_voor():
    dag = ts("2026-01-01T00:00")
    uren = [(dag + i * 3600, 0.01, 0.4, 0.07) for i in range(48)]
    b = k.warmte_van_bron(uren, TZ)
    assert b[date(2026, 1, 2)].uren == 24
    # Zelf ingevoerd: 3,38 GJ in januari. De bron telt er 0,48; de rest gaat
    # naar de 29 dagen die de bron niet heeft.
    d = k.warmte_per_dag([], {"2026-01": 3.38}, b)
    assert d[date(2026, 1, 1)] == (pytest.approx(0.24), False)
    assert d[date(2026, 1, 9)] == (pytest.approx(0.1), True)
    assert sum(gj for gj, _ in d.values()) == pytest.approx(3.38)

    dagen = [date(2026, 1, 1) + timedelta(days=i) for i in range(3)]
    grens = [dag + i * 86400 for i in range(4)]
    t = [tarief(soort="warmte", vast_per_maand=0)]
    een, _, drie = k.warmte(d, grens, dagen, t, TZ, b)
    assert een["verbruik"] == pytest.approx(9.6) and een["bron"]
    assert een["vast"] == pytest.approx(1.68)
    assert drie["verbruik"] == pytest.approx(4) and not drie["bron"]


def test_warmte_van_bron_zonder_kosten():
    """Zonder kosten, of met 0 euro bij verbruik, geldt het eigen tarief."""
    dag = ts("2026-01-01T00:00")
    for kosten, vast in ((None, None), (0.0, 0.0)):
        b = k.warmte_van_bron([(dag, 0.5, kosten, vast)], TZ)
        d = k.warmte_per_dag([], {}, b)
        t = [tarief(soort="warmte", vast_per_maand=0)]
        r = k.warmte(d, [dag, dag + 86400], [date(2026, 1, 1)], t, TZ, b)[0]
        assert r["verbruik"] == pytest.approx(20)
    # Een dag zonder verbruik kost wel vast.
    b = k.warmte_van_bron([(dag, 0.0, 0.0, 1.8)], TZ)
    assert b[date(2026, 1, 1)].vast == 1.8


def test_dag_van_25_uur():
    begin = ts("2026-10-25T00:00")
    b = k.warmte_van_bron([(begin + i * 3600, 0.1, None, None) for i in range(26)], TZ)
    assert [x.uren for x in b.values()] == [25, 1]

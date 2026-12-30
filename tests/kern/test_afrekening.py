"""De jaarafrekening per contractjaar."""

from datetime import date

import pytest

from custom_components.energiepilot.kern import afrekening as a
from custom_components.energiepilot.kern import kosten as k

from .test_kosten import TZ, tarief, ts


def jaren(tarieven, vandaag="2026-12-30"):
    return [
        (j["begin"].isoformat(), j["eind"].isoformat())
        for j in a.contractjaren(tarieven, date.fromisoformat(vandaag))
    ]


def test_contractjaren_met_prijswijziging():
    t = [
        tarief("2025-07-27", "2025-12-31", salderen=True, contractstart="27-07"),
        tarief("2026-01-01", "2026-07-26", salderen=True, contractstart="27-07"),
        tarief("2026-07-27"),
    ]
    assert jaren(t) == [
        ("2025-07-27", "2026-07-27"),
        ("2026-07-27", "2027-07-27"),
    ]


def test_contract_dat_op_de_verjaardag_stopt():
    assert jaren([tarief("2023-07-26", "2024-07-26")]) == [("2023-07-26", "2024-07-27")]


def test_lopend_contract_en_toekomstig_contract():
    t = [tarief("2024-03-01", "2026-12-31"), tarief("2027-01-15")]
    # Een jaar vooruit is al te bekijken.
    assert jaren(t, "2024-04-01") == [
        ("2024-03-01", "2025-03-01"),
        ("2025-03-01", "2026-03-01"),
    ]
    assert jaren(t)[-1] == ("2027-01-15", "2028-01-15")


def test_verwachting_neemt_dezelfde_weekdag():
    bron = {(ts("2026-01-05T12:00"), 900): {"net_in": 2.0}}
    nog, zonder = a.verwachting(
        bron, date(2027, 1, 1), date(2027, 1, 6), date(2027, 1, 4), TZ
    )
    assert nog == {(ts("2027-01-04T12:00"), 900): {"net_in": 2.0}}
    assert zonder == [date(2027, 1, 5)]


def rekening(tarieven, blokken, begin="2026-01-01", eind="2027-01-01", bonus=0.0):
    w = {(ts(t), 900): {"net_in": i, "net_uit": u} for t, i, u in blokken}
    return a.rekening(
        w,
        date.fromisoformat(begin),
        date.fromisoformat(eind),
        tarieven,
        k.Markt(),
        TZ,
        bonus,
    )


def test_salderen_vaste_kosten_en_bonus():
    t = [
        tarief(
            salderen=True,
            prijs=0.30,
            vergoeding=0.05,
            terugleverkosten=0.01,
            vast_per_maand=30,
            vermindering_per_jaar=365,
        )
    ]
    r = rekening(t, [("2026-06-02T12:00", 100, 150)], bonus=10)
    bedragen = {x["naam"]: x["bedrag"] for x in r["regels"]}
    assert bedragen == {
        "Afname": 30.0,
        "Gesaldeerd": -30.0,
        "Vergoeding overschot": -2.5,
        "Terugleverkosten": 1.5,
        "Vaste leveringskosten": 360.0,
        "Vermindering energiebelasting": -365.0,
        "Eenmalige bonus": -10.0,
    }
    assert r["totaal"] == pytest.approx(-16.0)
    assert r["maanden"] == 12


def test_prijswijziging_geeft_regels_per_periode():
    t = [
        tarief("2026-01-01", "2026-06-30", prijs=0.30),
        tarief("2026-07-01", "2026-12-31", prijs=0.40),
    ]
    r = rekening(t, [("2026-03-02T12:00", 10, 0), ("2026-08-03T12:00", 10, 0)])
    assert [(x["naam"], x["bedrag"]) for x in r["regels"][:2]] == [
        ("Afname, 01-01 t/m 30-06", 3.0),
        ("Afname, 01-07 t/m 31-12", 4.0),
    ]


def test_zonder_tarief_geen_totaal():
    r = rekening([tarief("2026-01-01", "2026-06-30")], [])
    assert r["totaal"] is None
    assert a.samenvat(r["gaten"], str) == "2026-07-01 t/m 2026-12-31"


def test_verwachte_beursprijs():
    g = {"vorm": "dynamisch", "opslag": 0.02, "energiebelasting": 0.1, "btw": 21}
    t = [tarief("2027-01-01", **g)]
    blok = {(ts("2027-03-03T12:00"), 900): {"net_in": 1.0}}
    eerder = [(ts("2026-03-04T12:00"), 900, 0.07)]
    assert a.verwachte_prijzen(blok, t, eerder, TZ) == [
        (ts("2027-03-03T12:00"), 900, 0.07)
    ]
    # Niets van een jaar eerder: het gemiddelde van dat uur.
    ander = [(ts("2026-12-01T12:00"), 900, 0.05), (ts("2026-12-02T12:00"), 900, 0.15)]
    assert a.verwachte_prijzen(blok, t, ander, TZ)[0][2] == pytest.approx(0.10)

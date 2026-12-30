"""Onthouden uitkomsten mogen nooit ouder zijn dan de gegevens eronder."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.energiepilot.kern.controle import Meterstaat
from custom_components.energiepilot.kern.kosten import controleer_tarief
from custom_components.energiepilot.kern.meten import Blok
from custom_components.energiepilot.opslag import Database, Schrijf
from custom_components.energiepilot.rapport import rapport

TZ = ZoneInfo("Europe/Amsterdam")
VANDAAG = date(2026, 6, 1)


def ts(*d):
    return int(datetime(*d, tzinfo=TZ).timestamp())


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path)
    db.open()
    meter = {"rol": "net_in", "bron": "s.in", "naam": "In"}
    ids = db.zet_meters([{**meter, "soort": "stroom", "eenheid": "kWh"}])
    db.meter = next(iter(ids.values()))
    zet_tarief(db, 0.30)
    for jaar in (2024, 2025, 2026):
        meet(db, ts(jaar, 5, 1, 12), 10)
    yield db
    db.sluit()


def zet_tarief(db, prijs, id_=None):
    gegevens = {"vorm": "vast", "prijs": prijs, "vast_per_maand": 0, "salderen": True}
    t = {"soort": "stroom", "van": "2024-01-01", "tot": None, "gegevens": gegevens}
    db.zet_tarief(controleer_tarief({**t, "id": id_}, []), None)


def meet(db, start, kwh, prijzen=()):
    blok = Blok(kwh=kwh, gedekt_s=900)
    db.schrijf([Schrijf(db.meter, Meterstaat(), {start: blok})], 900, prijzen)


def inkoop(db, per="jaar"):
    r = rapport(db, date(2024, 1, 1), date(2026, 12, 31), per, TZ, VANDAAG)
    return [k["inkoop"] if k else 0 for k in r["kosten"]]


def test_nieuw_kwartier_telt_meteen_mee(db):
    assert inkoop(db) == [3, 3, 3]
    meet(db, ts(2026, 5, 2, 12), 10)
    assert inkoop(db) == [3, 3, 6]


def test_correctie_in_een_afgesloten_jaar(db):
    inkoop(db)
    meet(db, ts(2024, 5, 2, 12), 10)
    assert inkoop(db) == [6, 3, 3]
    assert sum(inkoop(db, "maand")) == pytest.approx(12)


def test_ander_tarief_rekent_alles_opnieuw(db):
    inkoop(db)
    zet_tarief(db, 0.40, db.tarieven()[0]["id"])
    assert inkoop(db) == [4, 4, 4]


def test_warmte_wijzigen(db):
    def gj():
        r = rapport(db, date(2025, 1, 1), date(2025, 12, 31), "maand", TZ, VANDAAG)
        return r["warmte"][2] and r["warmte"][2]["gj"]

    gj()
    db.zet_warmte("2025-03", 2.5, False)
    assert gj() == 2.5


def test_afgesloten_jaar_blijft_bewaard(db):
    inkoop(db)
    voor = [k for k, v in db._bewaard.items() if k[0] == "stroom"]
    meet(db, ts(2026, 5, 2, 12), 10)
    over = [k for k in voor if db.is_bewaard(k)]
    assert [k[1].year for k in over] == [2024, 2025]


def test_wijziging_tijdens_het_rekenen_wordt_niet_bewaard(db):
    def reken():
        meet(db, ts(2026, 5, 3, 12), 1)
        return "oud"

    assert db.bewaar("x", reken) == "oud"
    assert not db.is_bewaard("x")


def test_voorschot_en_warmte_laten_stroom_staan(db):
    inkoop(db)
    voor = [k for k in db._bewaard if k[0] == "stroom"]
    db.zet_afrekening("2024-01-01", 10, None)
    db.zet_warmte("2025-03", 2.5, False)
    assert voor and all(db.is_bewaard(k) for k in voor)

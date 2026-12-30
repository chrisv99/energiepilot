"""Verbruik van een airco verdelen over verwarmen, koelen en stand-by."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.energiepilot.kern.controle import Meterstaat
from custom_components.energiepilot.kern.klimaat import aandelen, samen, tijden
from custom_components.energiepilot.kern.kosten import controleer_tarief
from custom_components.energiepilot.kern.meten import Blok
from custom_components.energiepilot.opslag import Database, Schrijf
from custom_components.energiepilot.rapport import rapport

TZ = ZoneInfo("Europe/Amsterdam")
DAG = date(2026, 6, 1)
T = int(datetime(2026, 6, 1, 12, tzinfo=TZ).timestamp())
AIRCO = {"rol": "apparaat", "bron": "s.airco", "naam": "Airco"}
AIRCO |= {"soort": "stroom", "eenheid": "kWh"}


@pytest.mark.parametrize(
    ("standen", "uit"),
    [
        (["verwarmen", "standby", "standby"], "verwarmen"),
        (["koelen", None], "koelen"),
        (["standby", "standby"], "standby"),
        (["standby", None], None),
        (["verwarmen", "koelen"], None),
    ],
)
def test_samen(standen, uit) -> None:
    assert samen(standen) == uit


def test_tijden() -> None:
    een = [(-50, "standby"), (300, "verwarmen"), (1200, "standby")]
    twee = [(0, "standby"), (1500, None)]
    uit = tijden([een, twee], 0, 1800)
    assert uit == {0: (600, 0, 300), 900: (300, 0, 300)}
    assert tijden([], 0, 1800) == {}


def test_aandelen() -> None:
    bekend = {0: (300, 0, 600), 900: (100, 300, 0), 1800: (0, 0, 900)}
    assert aandelen(bekend, 0, 900) == {"verwarmen": 1}
    assert aandelen(bekend, 900, 900) == {"verwarmen": 0.25, "koelen": 0.75}
    assert aandelen(bekend, 1800, 900) == {"standby": 1}
    assert aandelen(bekend, 2700, 900) == {"rest": 1}
    # Een uur telt zijn kwartieren samen.
    assert aandelen(bekend, 0, 3600)["koelen"] == pytest.approx(300 / 700)


@pytest.fixture
def db(tmp_path):
    db = Database(tmp_path)
    db.open()
    net = {**AIRCO, "rol": "net_in", "bron": "s.in", "naam": "In"}
    ids = db.zet_meters([AIRCO, net])
    db.schrijf(
        [
            Schrijf(m, Meterstaat(), {T + 900 * i: Blok(1.0, 900) for i in range(4)})
            for m in ids.values()
        ],
        900,
    )
    g = {"vorm": "vast", "prijs": 0.5}
    t = {"soort": "stroom", "naam": "x", "van": "2026-01-01", "gegevens": g}
    db.zet_tarief({"id": None, "tot": None, **controleer_tarief(t, [])}, None)
    yield db
    db.sluit()


def dag(db, per="dag"):
    return rapport(db, DAG, DAG, per, TZ, DAG)


def delen(db):
    w = dag(db)["blokken"][0]["waarden"]
    return {k: v for k, v in w.items() if k.startswith("deel:")}


def test_zonder_keuze_verandert_er_niets(db) -> None:
    r = dag(db)
    assert r["blokken"][0]["waarden"] == {"apparaat:Airco": 4, "net_in": 4}
    assert r["deel_uren"] == []


def test_rapport(db) -> None:
    voor = dag(db)
    db.zet_klimaat({"Airco": ["climate.a"]})
    assert delen(db) == {"deel:rest:Airco": 4}
    db.zet_klimaat_tijden(
        "Airco", ["climate.a"], {T: (900, 0, 0), T + 900: (0, 900, 0)}
    )
    db.zet_klimaat_tijden("Airco", ["climate.a"], {T + 1800: (0, 0, 900)})
    r = dag(db)
    assert delen(db) == {
        f"deel:{d}:Airco": 1 for d in ("verwarmen", "koelen", "standby", "rest")
    }
    # Het gewone verbruik en de rekening veranderen niet door de splitsing.
    assert r["blokken"][0]["waarden"]["apparaat:Airco"] == 4
    k, oud = r["kosten"][0], voor["kosten"][0]
    assert k["apparaten"]["deel:koelen:Airco"] == pytest.approx(0.5)
    assert {**k, "apparaten": 0} == {**oud, "apparaten": 0}
    (uur,) = [u for u in dag(db, "dagdeel")["deel_uren"] if u["kwh"]]
    assert uur["kwh"]["deel:verwarmen:Airco"] == 1
    assert uur["kosten"]["deel:verwarmen:Airco"] == pytest.approx(0.5)
    assert db.klimaat()["Airco"][1] == T + 1800


def test_andere_keuze_en_naam(db) -> None:
    db.zet_klimaat({"Airco": ["climate.a"]})
    db.zet_klimaat_tijden("Airco", ["climate.a"], {T: (900, 0, 0)})
    # Een nieuwe naam neemt de standen mee.
    db.zet_meters([{**AIRCO, "naam": "Boven"}])
    db.zet_klimaat({"Boven": ["climate.a"]})
    assert delen(db)["deel:verwarmen:Boven"] == 1
    # Andere units: opnieuw lezen, wat er stond blijft.
    db.zet_klimaat({"Boven": ["climate.b"]})
    assert db.klimaat() == {"Boven": (["climate.b"], None)}
    db.zet_klimaat_tijden("Boven", ["climate.a"], {T + 900: (900, 0, 0)})
    assert delen(db) == {"deel:verwarmen:Boven": 1, "deel:rest:Boven": 3}
    # Leeg gemaakt: weer een gewoon apparaat.
    db.zet_klimaat({})
    assert delen(db) == {}


def test_van_versie_6(db, tmp_path) -> None:
    db.db.executescript(
        "DROP TABLE klimaat; DROP TABLE klimaat_tijd; PRAGMA user_version = 6"
    )
    db.sluit()
    db.open()
    assert db.klimaat() == {}
    assert dag(db)["blokken"][0]["waarden"]["net_in"] == 4

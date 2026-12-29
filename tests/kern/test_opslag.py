"""De database: optellen, herstellen, kopieën en versies."""

from datetime import date
import sqlite3

import pytest

from custom_components.energiepilot.kern.controle import Meterstaat
from custom_components.energiepilot.kern.meten import Blok
from custom_components.energiepilot.opslag import Database, Schrijf, TeNieuw

NET = {"rol": "net_in", "bron": "sensor.a", "naam": "Net", "soort": "stroom"}
NET["eenheid"] = "kWh"


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "energiepilot")
    d.open()
    yield d
    d.sluit()


def regel(m, kwh, geschat=False, ts=900.0):
    return Schrijf(m, Meterstaat(ts, 5.0, ts), {900: Blok(kwh, 60, geschat)})


def test_optellen_en_staat(db) -> None:
    m = db.zet_meters([NET])[("net_in", "sensor.a")]
    db.schrijf([regel(m, 0.1)], 900)
    db.schrijf([regel(m, 0.2, True)], 900)
    db.schrijf([regel(m, 0.3)], 900)
    (r,) = db.verbruik(0, 1800)
    assert r["hoeveelheid"] == pytest.approx(0.6)
    assert (r["kwaliteit"], r["gedekt_s"]) == ("geschat", 180)
    assert db.staat(m).stand == 5.0
    assert db.zet_meters([NET])[("net_in", "sensor.a")] == m


def test_alles_of_niets(db) -> None:
    m = db.zet_meters([NET])[("net_in", "sensor.a")]
    with pytest.raises(sqlite3.Error):
        db.schrijf([regel(m, 0.1), regel(99, 0.1)], 900)
    assert db.verbruik(0, 1800) == []
    assert db.staat(m).ts is None


def test_hernoemen_houdt_reeks(db) -> None:
    m = db.zet_meters([NET])[("net_in", "sensor.a")]
    db.hernoem_bron("sensor.a", "sensor.b")
    assert db.zet_meters([{**NET, "bron": "sensor.b"}]) == {("net_in", "sensor.b"): m}


def test_kopie_en_herstel(tmp_path) -> None:
    d = Database(tmp_path)
    d.open()
    m = d.zet_meters([NET])[("net_in", "sensor.a")]
    d.schrijf([regel(m, 1.5)], 900)
    assert d.maak_kopie(date(2027, 1, 1))
    assert not d.maak_kopie(date(2027, 1, 5))
    for dag in (8, 15, 22, 29):
        assert d.maak_kopie(date(2027, 1, dag))
    assert [k.name[-5:-3] for k in d.kopieen()] == ["08", "15", "22", "29"]
    d.sluit()
    d.kopieen()[-1].write_bytes(b"kapot" * 1000)
    d.pad.write_bytes(b"onzin" * 5000)
    d = Database(tmp_path)
    d.open()
    assert d.hersteld == "kopie-2027-01-22.db"
    assert d.verbruik(0, 1800)[0]["hoeveelheid"] == 1.5
    assert len(list(tmp_path.glob("beschadigd-*.db"))) == 1
    d.sluit()


def test_nieuwere_versie_blijft_heel(tmp_path) -> None:
    d = Database(tmp_path)
    d.open()
    d.db.execute("PRAGMA user_version = 99")
    d.sluit()
    with pytest.raises(TeNieuw):
        Database(tmp_path).open()
    assert not list(tmp_path.glob("beschadigd*"))

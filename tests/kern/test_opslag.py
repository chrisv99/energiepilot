"""De database: optellen, herstellen, kopieën en versies."""

from datetime import date
import sqlite3

import pytest

from custom_components.energiepilot.kern.controle import Meterstaat, verwerk
from custom_components.energiepilot.kern.historie import herzien
from custom_components.energiepilot.kern.meten import KWARTIER_S, Blok, verdeel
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


def test_van_versie_1(tmp_path) -> None:
    """De database van 0.1.0 wordt bijgewerkt zonder verlies."""
    d = Database(tmp_path)
    d.open()
    m = d.zet_meters([NET])[("net_in", "sensor.a")]
    d.schrijf([regel(m, 1.5)], 900)
    d.db.execute("ALTER TABLE meter DROP COLUMN historie")
    d.db.execute("PRAGMA user_version = 1")
    d.sluit()
    d.open()
    assert d.historie(m) == {}
    assert d.verbruik(0, 1800)[0]["hoeveelheid"] == 1.5
    d.sluit()


def test_vervangen_sensor_telt_niet_dubbel(db) -> None:
    oud = db.zet_meters([NET])[("net_in", "sensor.a")]
    db.schrijf([regel(oud, 1, ts=5000.0)], 900)
    nieuw = {**NET, "bron": "sensor.b"}
    b = db.zet_meters([nieuw])[("net_in", "sensor.b")]
    assert db.historie(b)["ondergrens"] == 5000.0
    db.schrijf([regel(b, 1, ts=9000.0)], 900)
    # Terug naar de oude: die begint opnieuw waar de andere ophield.
    db.zet_meters([NET])
    assert db.staat(oud).ts is None
    assert db.historie(oud)["ondergrens"] == 9000.0
    # Erbij in plaats van in de plaats van: gewoon alles.
    c = db.zet_meters([NET, {**NET, "rol": "zon", "bron": "sensor.z"}])
    assert db.historie(c[("zon", "sensor.z")]) == {}


def test_van_versie_2(tmp_path) -> None:
    """De database van 0.2.0 en 0.3.0 krijgt de tabellen voor warmte."""
    d = Database(tmp_path)
    d.open()
    m = d.zet_meters([NET])[("net_in", "sensor.a")]
    d.schrijf([regel(m, 1.5)], 900)
    d.db.execute("DROP TABLE warmte_stand")
    d.db.execute("DROP TABLE warmte_maand")
    d.db.execute("PRAGMA user_version = 2")
    d.sluit()
    d.open()
    assert d.warmte() == ([], {})
    assert d.verbruik(0, 1800)[0]["hoeveelheid"] == 1.5
    d.sluit()


@pytest.mark.parametrize("begin", [0, 3, 8, 12])
def test_achteraf_verplaatst_verbruik_raakt_niet_kwijt(db, begin) -> None:
    """Een droger wordt pas na afloop geteld en daarna op de juiste tijd gezet."""
    m = db.zet_meters([{**NET, "rol": "apparaat"}])[("apparaat", "sensor.a")]
    van, tot = 36_000 + begin * 60, 36_000 + begin * 60 + 4800

    def echt(t):
        return 5 + min(max(t - van, 0), 4800) / 4800 * 0.6

    def tel(staat, reeks) -> None:
        for ts, stand in reeks:
            u = verwerk(staat, ts, stand, 10)
            blokken = verdeel(u, KWARTIER_S)
            standen = [(ts, stand)] if ts % 300 == 0 else []
            r = Schrijf(m, staat, blokken, u.afwijkingen, standen)
            db.schrijf([r], KWARTIER_S)

    einde = 45_000
    tel(
        Meterstaat(),
        [
            (t, 5 + min(max(t - tot, 0) / 1200, 0.6))
            for t in range(28_800, einde + 1, 60)
        ],
    )
    nu = [(t, echt(t)) for t in range(28_800, einde + 1, 300)]
    i = herzien(db.standen(m, 0), nu)
    staat = db.knip(m, nu, i)
    tel(staat, [r for r in nu if r[0] > staat.ts])
    per_kwartier = {r["start"]: r["hoeveelheid"] for r in db.verbruik(0, 50_000)}
    assert sum(per_kwartier.values()) == pytest.approx(0.6)
    for q in range(36_000, 42_000, 900):
        assert per_kwartier[q] == pytest.approx(echt(q + 900) - echt(q), abs=0.002)
    assert herzien(db.standen(m, 0), nu) is None


def test_warmtebron(tmp_path) -> None:
    d = Database(tmp_path)
    d.open()
    d.db.execute("DROP TABLE warmte_bron")
    d.db.execute("DROP TABLE warmte_uur")
    d.db.execute("PRAGMA user_version = 3")
    d.sluit()
    d.open()
    assert d.warmtebron()["bron"] is None and d.warmte_uren() == []
    d.zet_warmte_uren("eneco:a", [(0, 1.0, None, None)])
    assert d.warmte_uren() == []  # niet gekoppeld
    d.koppel_warmte("eneco:a", "Eneco")
    d.zet_warmte_uren("eneco:a", [(i * 3600, 1.0, 2.0, 0.1) for i in range(5)])
    # Verbeterde uren vervangen de tijd die ze beslaan, en niets daarbuiten.
    d.zet_warmte_uren("eneco:a", [(3600, 3.0, 6.0, 0.1), (3 * 3600, 1.0, 2.0, 0.1)])
    assert [(s // 3600, gj) for s, gj, *_ in d.warmte_uren()] == [
        (0, 1.0),
        (1, 3.0),
        (3, 1.0),
        (4, 1.0),
    ]
    d.hernoem_warmte("eneco:a", "eneco:b")
    assert d.warmtebron()["bron"] == "eneco:b" and d.warmtebron()["gj"] == 6.0
    d.koppel_warmte(None)
    assert d.warmtebron()["aantal"] == 4
    d.koppel_warmte(None, wis=True)
    assert d.warmtebron()["aantal"] == 0
    d.sluit()

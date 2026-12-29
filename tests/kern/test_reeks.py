from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.energiepilot.kern.reeks import TeVeel, reeks

TZ = ZoneInfo("Europe/Amsterdam")


def rij(wanneer, kwh, rol="net_in", naam="Van het net", duur=900, k="gemeten"):
    t = int(datetime.fromisoformat(wanneer).replace(tzinfo=TZ).timestamp())
    return {
        "rol": rol,
        "naam": naam,
        "start": t,
        "duur": duur,
        "hoeveelheid": kwh,
        "kwaliteit": k,
    }


def test_maanden_van_een_jaar():
    r = reeks(
        [
            rij("2026-01-31T23:45", 1),
            rij("2026-02-01T00:00", 2, k="geschat"),
            rij("2027-01-01T00:00", 9),
        ],
        date(2026, 1, 1),
        date(2026, 12, 31),
        "maand",
        TZ,
    )
    assert [b["waarden"].get("net_in", 0) for b in r["blokken"]] == [1, 2] + [0] * 10
    assert r["blokken"][1]["geschat"] == 2


@pytest.mark.parametrize(
    ("dag", "uren"),
    [(date(2026, 3, 29), 23), (date(2026, 6, 1), 24), (date(2026, 10, 25), 25)],
)
def test_dag_met_zomer_en_wintertijd(dag, uren):
    r = reeks([], dag, dag, "uur", TZ)
    assert len(r["blokken"]) == uren
    assert len(reeks([], dag, dag, "kwartier", TZ)["blokken"]) == uren * 4
    assert len(reeks([], dag, dag, "dagdeel", TZ)["blokken"]) == 4


def test_apparaten_apart_en_uurwaarden_geen_kwartieren():
    r = reeks(
        [
            rij("2025-05-01T10:00", 1, "apparaat", "Airco", 3600),
            rij("2025-05-01T13:00", 2, duur=3600),
        ],
        date(2025, 5, 1),
        date(2025, 5, 1),
        "dagdeel",
        TZ,
    )
    assert r["kwartieren"] is False
    assert r["blokken"][1]["waarden"] == {"apparaat:Airco": 1}
    assert r["blokken"][2]["waarden"] == {"net_in": 2}
    assert [m["sleutel"] for m in r["meters"]] == ["apparaat:Airco", "net_in"]


def test_te_lange_periode_geweigerd():
    with pytest.raises(TeVeel):
        reeks([], date(2026, 1, 1), date(2026, 12, 31), "kwartier", TZ)

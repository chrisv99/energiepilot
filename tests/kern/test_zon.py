"""Zelf gebruikte zon: direct of via de accu."""

import pytest

from custom_components.energiepilot.kern.zon import accurijen, via_accu


@pytest.mark.parametrize(
    ("w", "kwh"),
    [
        # Huis 1, accu 2, terug 1: alles van de zon.
        ({"zon": 4, "laden": 2, "net_uit": 1}, 2),
        # Het huis neemt alle zon; de accu laadt van het net.
        ({"zon": 1, "laden": 2, "net_in": 3}, 0),
        # Zon 3, huis 2: 1 naar de accu, de andere 1 kwam van het net.
        ({"zon": 3, "laden": 2, "net_in": 1}, 1),
        ({"laden": 2, "net_in": 2.5}, 0),
        ({"zon": 3, "net_uit": 1}, 0),
        ({"zon": 1, "ontladen": 2, "net_uit": 2}, 0),
    ],
)
def test_via_accu(w, kwh) -> None:
    assert via_accu(w) == pytest.approx(kwh)


def test_accurijen() -> None:
    (r,) = accurijen({(0, 900): {"zon": 1, "laden": 1}, (900, 900): {"zon": 1}})
    assert (r["rol"], r["start"], r["hoeveelheid"]) == ("zon_accu", 0, 1)

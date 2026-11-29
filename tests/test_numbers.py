from decimal import Decimal as D

import pytest

from app.i18n.numbers import format_inr, format_percent, group_indian


@pytest.mark.parametrize(
    ("n", "text"),
    [(0, "0"), (640, "640"), (1340, "1,340"), (123456, "1,23,456"), (12345678, "1,23,45,678")],
)
def test_group_indian(n, text) -> None:
    assert group_indian(n) == text


@pytest.mark.parametrize(
    ("amount", "always", "text"),
    [
        ("640", False, "₹640"),
        ("1340.00", False, "₹1,340"),
        ("123456.5", False, "₹1,23,456.50"),
        ("3", True, "₹3.00"),
        ("2.5", True, "₹2.50"),
        ("0.335", False, "₹0.34"),
        ("-20", False, "-₹20"),
    ],
)
def test_format_inr(amount, always, text) -> None:
    assert format_inr(D(amount), always_paise=always) == text


@pytest.mark.parametrize(
    ("ratio", "text"),
    [("0.1", "10%"), ("0.0465", "4.7%"), ("0", "0%"), ("1", "100%"), ("0.5110", "51.1%")],
)
def test_format_percent(ratio, text) -> None:
    assert format_percent(D(ratio)) == text

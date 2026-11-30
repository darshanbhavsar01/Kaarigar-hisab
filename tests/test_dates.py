"""app/services/dates.py: spoken day words -> a date, never a guess."""

import datetime as dt

import pytest

from app.services.dates import resolve

TODAY = dt.date(2026, 12, 13)  # a Sunday


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        (None, TODAY),
        ("  ", TODAY),
        ("aaj", TODAY),
        ("आज", TODAY),
        ("kal", dt.date(2026, 12, 12)),
        ("Kal ke", dt.date(2026, 12, 12)),
        ("gai kale", dt.date(2026, 12, 12)),
        ("ગઈ કાલે", dt.date(2026, 12, 12)),
        ("कल", dt.date(2026, 12, 12)),
        ("parso", dt.date(2026, 12, 11)),
        ("परसों", dt.date(2026, 12, 11)),
        ("day before yesterday", dt.date(2026, 12, 11)),
        ("somvar", dt.date(2026, 12, 7)),
        ("सोमवार को", dt.date(2026, 12, 7)),
        ("ravivar", TODAY),  # today is Sunday
        ("10 Dec", dt.date(2026, 12, 10)),
        ("Dec 10", dt.date(2026, 12, 10)),
        ("10th december", dt.date(2026, 12, 10)),
        ("૧૦ ડિસેમ્બર", dt.date(2026, 12, 10)),
        ("20 Dec", dt.date(2025, 12, 20)),  # still ahead this year -> last year
        ("10/12", dt.date(2026, 12, 10)),
        ("10/12/2026", dt.date(2026, 12, 10)),
        ("10-12-26", dt.date(2026, 12, 10)),
        ("2026-12-01", dt.date(2026, 12, 1)),
    ],
)
def test_resolves(said: str | None, expected: dt.date) -> None:
    assert resolve(said, TODAY) == expected


@pytest.mark.parametrize(
    "said",
    ["agle hafte", "31 Feb", "32/13", "10/12/2027", "2027-01-01", "kabhi", "Xyz 5", "31/2/2026"],
)
def test_unclear_or_future_is_none(said: str) -> None:
    assert resolve(said, TODAY) is None


def test_leap_day_rolled_back_to_a_year_without_it() -> None:
    assert resolve("29 Feb", dt.date(2028, 2, 28)) is None
    assert resolve("29 Feb", dt.date(2028, 3, 1)) == dt.date(2028, 2, 29)

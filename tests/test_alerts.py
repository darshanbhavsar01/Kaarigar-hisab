from datetime import date
from decimal import Decimal as D

import pytest

from app.config import WageRate
from app.ledger import alerts as a
from app.ledger.alerts import HighRejection, RateCut, Severity, UnreturnedMaterial
from app.ledger.engine import BatchIn, RejectionIn, ReturnIn, earnings_between
from tests.demo_case import (
    NOVEMBER_WORKING_DAYS,
    RAMESH,
    RAMESH_BATCHES,
    SETHJI,
    SETHJI_BATCHES,
)

DAY = date(2026, 11, 15)


def batch(id, rate, item="Aari", contractor=RAMESH, on=DAY, returns=(), rejections=()):
    return BatchIn(
        id,
        contractor,
        item,
        100,
        D(rate),
        on,
        tuple(ReturnIn(n, on) for n in returns),
        tuple(RejectionIn(n, kept, on) for n, kept in rejections),
    )


# --- Demo case ---


def test_demo_rate_cut_amber() -> None:
    assert a.rate_cuts(RAMESH_BATCHES) == [
        RateCut(RAMESH, "Aari embroidery", D("3.00"), D("2.50"), batch_id=3)
    ]


def test_demo_red_flags_on_batch_one() -> None:
    assert a.rejection_alerts(RAMESH, RAMESH_BATCHES) == [
        UnreturnedMaterial(RAMESH, batch_id=1, pieces=20),
        HighRejection(RAMESH, D("0.1000"), batch_id=1),
    ]


def test_demo_contractor_alerts_red_first() -> None:
    alerts = a.contractor_alerts(RAMESH, RAMESH_BATCHES)
    assert [x.severity for x in alerts] == [Severity.DANGER, Severity.DANGER, Severity.WARNING]


def test_demo_sethji_is_clean() -> None:
    assert a.contractor_alerts(SETHJI, SETHJI_BATCHES) == []


def test_demo_fair_wage_268_per_day_about_half() -> None:
    earned = earnings_between(RAMESH_BATCHES, date(2026, 11, 1), date(2026, 11, 30))
    fw = a.fair_wage(earned, NOVEMBER_WORKING_DAYS, date(2026, 11, 30))
    assert fw is not None
    assert fw.daily_average == D("268.00")
    assert fw.benchmark.daily == D("524.50")
    assert fw.ratio == D("0.5110")


# --- Rate cuts ---


def test_rate_cut_for_new_batch() -> None:
    cut = a.rate_cut_for_new(RAMESH_BATCHES, RAMESH, "AARI EMBROIDERY", D("2.00"))
    assert cut == RateCut(RAMESH, "AARI EMBROIDERY", D("2.50"), D("2.00"))
    assert cut.severity is Severity.WARNING


@pytest.mark.parametrize(("rate", "item"), [("2.50", "Aari embroidery"), ("3", "Aari embroidery"),
                                            ("1", "Papad")])  # fmt: skip
def test_no_rate_cut_when_same_higher_or_new_item(rate, item) -> None:
    assert a.rate_cut_for_new(RAMESH_BATCHES, RAMESH, item, D(rate)) is None


def test_rate_cuts_compare_only_consecutive_same_contractor_and_item() -> None:
    batches = [
        batch(1, "3.00", on=date(2026, 11, 1)),
        batch(2, "2.00", item="Zari", on=date(2026, 11, 2)),  # other item: ignored
        batch(3, "2.00", contractor=SETHJI, on=date(2026, 11, 3)),  # other contractor
        batch(4, "3.50", on=date(2026, 11, 4)),  # raise: fine
        batch(5, "3.25", on=date(2026, 11, 5)),  # cut vs 3.50
    ]
    assert a.rate_cuts(batches) == [RateCut(RAMESH, "Aari", D("3.50"), D("3.25"), batch_id=5)]


# --- Rejections ---


def test_returned_material_below_threshold_is_quiet() -> None:
    b = batch(1, "3", returns=(95,), rejections=((5, True),))
    assert a.rejection_alerts(RAMESH, [b]) == []


def test_contractor_level_high_rejection() -> None:
    batches = [batch(1, "3", returns=(85,), rejections=((15, True),))]
    assert a.rejection_alerts(RAMESH, batches) == [
        HighRejection(RAMESH, D("0.1500"), batch_id=1),
        HighRejection(RAMESH, D("0.1500")),
    ]


def test_custom_threshold_and_nothing_returned_yet() -> None:
    b = batch(1, "3", returns=(95,), rejections=((5, True),))
    assert len(a.rejection_alerts(RAMESH, [b], threshold=D("0.05"))) == 2
    assert a.rejection_alerts(RAMESH, [batch(2, "3")]) == []


def test_kept_material_sums_only_unreturned() -> None:
    b = batch(1, "3", returns=(90,), rejections=((3, False), (2, True), (4, False)))
    assert UnreturnedMaterial(RAMESH, 1, 7) in a.rejection_alerts(RAMESH, [b])


# --- Fair wage ---


@pytest.mark.parametrize(
    ("skill", "on", "daily"),
    [
        ("unskilled", date(2026, 10, 1), "524.50"),
        ("semi_skilled", date(2027, 3, 31), "534.50"),
    ],
)
def test_wage_rate_on_effective_dates(skill, on, daily) -> None:
    row = a.wage_rate_on(on, skill)
    assert row is not None
    assert row.daily == D(daily)


@pytest.mark.parametrize("on", [date(2026, 9, 30), date(2027, 4, 1)])
def test_no_benchmark_outside_table(on) -> None:
    assert a.wage_rate_on(on) is None
    assert a.fair_wage(D("1000"), 5, on) is None


def test_fair_wage_zero_days_is_none() -> None:
    assert a.fair_wage(D("1000"), 0, DAY) is None


def test_fair_wage_custom_table() -> None:
    table = (WageRate("Test", "unskilled", D("300"), date(2026, 1, 1), date(2026, 12, 31)),)
    fw = a.fair_wage(D("1000"), 3, DAY, table=table)
    assert fw is not None
    assert (fw.daily_average, fw.ratio) == (D("333.33"), D("1.1111"))

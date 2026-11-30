"""app/ledger/orders.py: order maths for karkhana mode (pure, 100% covered)."""

import datetime as dt
from decimal import Decimal as D

import pytest

from app.ledger import engine as le
from app.ledger import orders as lo

TODAY = dt.date(2026, 12, 13)


def order(qty: int = 120, rate: str = "6", due: dt.date = TODAY + dt.timedelta(days=2),
          closed: bool = False) -> lo.OrderIn:  # fmt: skip
    return lo.OrderIn(1, 9, "Aari", qty, D(rate), due, closed)


def batch(
    bid: int, pieces: int, rate: str, back: int = 0, rejected: int = 0,
    on: dt.date = TODAY - dt.timedelta(days=4), back_on: dt.date | None = None,
) -> le.BatchIn:  # fmt: skip
    day = back_on or on + dt.timedelta(days=2)
    rets = (le.ReturnIn(back, day),) if back else ()
    rejs = (le.RejectionIn(rejected, False, day),) if rejected else ()
    return le.BatchIn(bid, 2, "Aari", pieces, D(rate), on, rets, rejs)


SUNITA = batch(1, 100, "2.50", back=80)  # 20 still with her
FARIDA = batch(2, 20, "3.00", back=20)


def test_order_validation() -> None:
    with pytest.raises(le.LedgerError):
        order(qty=0)
    with pytest.raises(le.LedgerError):
        order(rate="-1")


def test_progress_and_margin_match_the_demo() -> None:
    o = order()
    assert lo.revenue(o) == D("720.00")
    assert lo.progress(o, [SUNITA, FARIDA]) == lo.Progress(100, 20, 0)
    assert lo.progress(o, []) == lo.Progress(0, 0, 120)
    # Rejected pieces are not ready and not out: they must be given out again.
    assert lo.progress(order(qty=50), [batch(3, 50, "3", back=40, rejected=10)]).not_given == 10
    assert lo.labour_cost([SUNITA, FARIDA]) == D("310.00")  # 200 + 50 committed + 60
    m = lo.order_margin(o, [SUNITA, FARIDA], [lo.CostIn(1, D("100"))])
    assert m == lo.Margin(D("720.00"), D("310.00"), D("100.00"), D("310.00"), D("0.4306"))
    free = lo.order_margin(order(rate="0"), [SUNITA], [])
    assert free.ratio is None and free.profit == D("-250.00")


@pytest.mark.parametrize(
    ("o", "batches", "risk"),
    [
        (order(), [SUNITA, FARIDA], lo.Risk.AT_RISK),  # due in 2 days, 20 short
        (order(due=TODAY + dt.timedelta(days=3)), [SUNITA], lo.Risk.ON_TRACK),
        (order(due=TODAY - dt.timedelta(days=1)), [SUNITA], lo.Risk.LATE),
        (order(due=TODAY - dt.timedelta(days=1)), [batch(4, 120, "2", back=120)], lo.Risk.ON_TRACK),
        (order(due=TODAY - dt.timedelta(days=1), closed=True), [], lo.Risk.ON_TRACK),
        (order(due=TODAY), [], lo.Risk.AT_RISK),
    ],
)
def test_delivery_risk(o: lo.OrderIn, batches: list[le.BatchIn], risk: lo.Risk) -> None:
    assert lo.delivery_risk(o, batches, TODAY) == risk


def test_money_in_and_out() -> None:
    o = order()
    assert lo.order_balance(o, [D("300")]) == D("420.00")
    assert lo.order_balance(o, [D("800")]) == D("-80.00")
    assert lo.buyer_due([o, order(qty=300, rate="7")], [D("300"), D("1000")]) == D("1520.00")
    assert lo.receivables([D("420"), D("-80"), D("1100")]) == D("1520.00")
    assert lo.payables([D("640"), D("60"), D("-10")]) == D("700.00")


def test_reliability() -> None:
    on_time = batch(1, 10, "2", back=10)  # back in 2 days, default turnaround 7
    late = batch(2, 10, "2", back=8, rejected=2, on=TODAY - dt.timedelta(days=20),
                 back_on=TODAY - dt.timedelta(days=5))  # fmt: skip
    overdue = batch(3, 10, "2", on=TODAY - dt.timedelta(days=10))  # still out, past due
    fresh = batch(4, 10, "2", on=TODAY - dt.timedelta(days=1))  # not judged yet
    order_due = batch(5, 10, "2", back=10, back_on=TODAY - dt.timedelta(days=1))
    result = lo.reliability(
        [on_time, late, overdue, fresh, order_due], {5: TODAY - dt.timedelta(days=2)}, TODAY
    )
    assert result.on_time == D("0.2500")  # 1 on time of 4 judged
    assert result.rejection == D("0.0667")  # 2 rejected of 30 finished pieces
    assert lo.reliability([], {}, TODAY) == lo.Reliability(None, None)
    assert lo.batch_due(fresh, None) == fresh.on + dt.timedelta(days=7)

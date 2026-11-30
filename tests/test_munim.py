"""app/ledger/munim.py: what to chase today and who is most reliable (pure, 100% covered)."""

import datetime as dt
from decimal import Decimal as D

from app.ledger import engine as le
from app.ledger import munim
from app.ledger import orders as lo

TODAY = dt.date(2026, 12, 13)


def batch(pieces: int, back: int, days_ago: int) -> le.BatchIn:
    on = TODAY - dt.timedelta(days=days_ago)
    rets = (le.ReturnIn(back, on + dt.timedelta(days=1)),) if back else ()
    return le.BatchIn(1, 2, "Zari", pieces, D("4"), on, rets, ())


def order(due_in: int, closed: bool = False) -> lo.OrderIn:
    return lo.OrderIn(1, 9, "Aari", 120, D("6"), TODAY + dt.timedelta(days=due_in), closed)


def test_work_out_too_long() -> None:
    assert munim.work_overdue_days(batch(150, 60, 6), TODAY) == 6
    assert munim.work_overdue_days(batch(150, 60, 5), TODAY) is None  # not yet more than 5
    assert munim.work_overdue_days(batch(150, 150, 20), TODAY) is None  # all back


def test_order_money_overdue() -> None:
    assert munim.order_overdue_days(order(-3), D("420"), TODAY) == 3
    assert munim.order_overdue_days(order(-3, closed=True), D("420"), TODAY) == 3
    assert munim.order_overdue_days(order(-3), D("0"), TODAY) is None  # paid up
    assert munim.order_overdue_days(order(0), D("420"), TODAY) is None  # due today


def test_unanswered_links() -> None:
    sent = TODAY - dt.timedelta(days=4)
    assert munim.link_waiting_days(sent, answered=False, today=TODAY) == 4
    assert munim.link_waiting_days(sent, answered=True, today=TODAY) is None
    assert munim.link_waiting_days(TODAY - dt.timedelta(days=3), False, TODAY) is None
    assert munim.days_until(TODAY + dt.timedelta(days=2), TODAY) == 2


def test_rank_karigars() -> None:
    scores = {
        "Sunita ben": lo.Reliability(D("1"), D("0.05")),
        "Farida": lo.Reliability(D("1"), None),  # nothing rejected counts as 0
        "Meena": lo.Reliability(None, D("0.0769")),  # nothing judged yet: left out
        "Asha": lo.Reliability(D("0.5"), D("0")),
        "Bina": lo.Reliability(D("1"), D("0")),
    }
    assert munim.rank_karigars(scores) == ["Bina", "Farida", "Sunita ben", "Asha"]
    assert munim.rank_karigars({}) == []


def test_profit_window_and_total() -> None:
    assert munim.in_profit_window(TODAY, TODAY)
    assert munim.in_profit_window(TODAY - dt.timedelta(days=29), TODAY)
    assert not munim.in_profit_window(TODAY - dt.timedelta(days=30), TODAY)
    assert not munim.in_profit_window(TODAY + dt.timedelta(days=1), TODAY)
    margins = [
        lo.Margin(D("720"), D("310"), D("100"), D("310"), None),
        lo.Margin(D("10"), D("20"), D("0"), D("-10.5"), None),
    ]
    assert munim.total_profit(margins) == D("299.50")
    assert munim.total_profit([]) == D("0.00")

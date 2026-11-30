"""Aaj Ka Munim rules: what is worth chasing today, and who is the most reliable karigar.

Pure functions over ledger inputs (no DB, no AI), 100% covered by tests.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

from app.ledger import engine as le
from app.ledger import orders as lo

WORK_PENDING_DAYS = 5  # karigar work still out after this many days is worth a reminder
LINK_UNANSWERED_DAYS = 3  # a sent hisaab with no reply after this many days


def work_overdue_days(batch: le.BatchIn, today: date) -> int | None:
    """Days a karigar has held pieces, once that is more than WORK_PENDING_DAYS."""
    days = (today - batch.on).days
    return days if le.pending(batch) > 0 and days > WORK_PENDING_DAYS else None


def order_overdue_days(order: lo.OrderIn, balance: Decimal, today: date) -> int | None:
    """Days past the delivery day for an order (open or closed) with money still to
    collect."""
    days = (today - order.due).days
    return days if balance > 0 and days > 0 else None


def link_waiting_days(sent: date, answered: bool, today: date) -> int | None:
    """Days a sent hisaab has waited for an answer, once that is more than 3."""
    days = (today - sent).days
    return days if not answered and days > LINK_UNANSWERED_DAYS else None


def days_until(due: date, today: date) -> int:
    return (due - today).days


def rank_karigars(scores: Mapping[str, lo.Reliability]) -> list[str]:
    """Most reliable first: on-time share (higher first), then rejection share (lower
    first), then name. Karigars with nothing judged yet are left out."""
    judged = [(name, r) for name, r in scores.items() if r.on_time is not None]
    judged.sort(key=lambda pair: (-(pair[1].on_time or 0), pair[1].rejection or 0, pair[0]))
    return [name for name, _ in judged]


PROFIT_WINDOW_DAYS = 30  # rolling, like Earnings, so the number does not reset on the 1st


def in_profit_window(created: date, today: date) -> bool:
    return 0 <= (today - created).days < PROFIT_WINDOW_DAYS


def total_profit(margins: Iterable[lo.Margin]) -> Decimal:
    return le.money(sum((m.profit for m in margins), le.ZERO))

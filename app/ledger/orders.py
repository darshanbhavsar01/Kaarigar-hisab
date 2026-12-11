"""Deterministic maths for karkhana mode: orders, margins, delivery risk, money in and out.

Pure functions, no database, no AI. A karigar batch is the same BatchIn as a worker's
batch (app/ledger/engine.py); this module only adds what an order needs on top.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from app.ledger import engine as le

AT_RISK_DAYS = 2
# A batch not linked to an order is expected back within this many days.
DEFAULT_TURNAROUND_DAYS = 7


@dataclass(frozen=True)
class OrderIn:
    id: int
    buyer_id: int
    item: str
    quantity: int
    sell_rate: Decimal
    due: date
    closed: bool = False

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise le.LedgerError("order quantity must be positive")
        if self.sell_rate < 0:
            raise le.LedgerError("sell rate cannot be negative")


@dataclass(frozen=True)
class CostIn:
    order_id: int
    amount: Decimal


class Risk(StrEnum):
    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    LATE = "late"


@dataclass(frozen=True)
class Progress:
    ready: int  # accepted pieces back from karigars
    with_karigars: int  # pending pieces still out
    not_given: int  # not yet given out (rejected pieces need giving out again)


@dataclass(frozen=True)
class Margin:
    revenue: Decimal
    labour: Decimal  # earned on returned pieces + pending pieces x rate (committed)
    materials: Decimal
    profit: Decimal
    ratio: Decimal | None  # profit / revenue; None when revenue is zero


def revenue(order: OrderIn) -> Decimal:
    return le.money(order.sell_rate * order.quantity)


def ready_pieces(batches: Iterable[le.BatchIn]) -> int:
    return sum(le.returned(b) for b in batches)


def progress(order: OrderIn, batches: Sequence[le.BatchIn]) -> Progress:
    ready = ready_pieces(batches)
    out = sum(le.pending(b) for b in batches)
    return Progress(ready, out, max(order.quantity - ready - out, 0))


def labour_cost(batches: Iterable[le.BatchIn]) -> Decimal:
    """What the karigars earn on these batches, counting pieces still with them."""
    return le.money(sum((le.earned(b) + b.rate * le.pending(b) for b in batches), le.ZERO))


def order_margin(order: OrderIn, batches: Sequence[le.BatchIn], costs: Iterable[CostIn]) -> Margin:
    rev, labour = revenue(order), labour_cost(batches)
    materials = le.money(sum((c.amount for c in costs), le.ZERO))
    profit = rev - labour - materials
    ratio = (profit / rev).quantize(le.RATIO_PLACES) if rev else None
    return Margin(rev, labour, materials, profit, ratio)


def delivery_risk(order: OrderIn, batches: Sequence[le.BatchIn], today: date) -> Risk:
    """Late once the due date has passed with pieces short; at risk inside the last
    AT_RISK_DAYS days with pieces short; otherwise (or when complete) on track."""
    if order.closed or ready_pieces(batches) >= order.quantity:
        return Risk.ON_TRACK
    if today > order.due:
        return Risk.LATE
    if (order.due - today).days <= AT_RISK_DAYS:
        return Risk.AT_RISK
    return Risk.ON_TRACK


def order_balance(order: OrderIn, received: Iterable[Decimal]) -> Decimal:
    """Order value minus money received against this order (can go below zero)."""
    return revenue(order) - le.money(sum(received, le.ZERO))


def buyer_due(orders: Iterable[OrderIn], received: Iterable[Decimal]) -> Decimal:
    """What a buyer owes across all orders, after every payment from them."""
    total = sum((revenue(o) for o in orders), le.ZERO)
    return le.money(total - sum(received, le.ZERO))


def receivables(buyer_dues: Iterable[Decimal]) -> Decimal:
    """ "Lena": positive buyer balances only (an advance is not money owed to him)."""
    return le.money(sum((d for d in buyer_dues if d > 0), le.ZERO))


def payables(karigar_dues: Iterable[Decimal]) -> Decimal:
    """ "Dena": what he owes karigars for work they returned."""
    return le.money(sum((d for d in karigar_dues if d > 0), le.ZERO))


@dataclass(frozen=True)
class Reliability:
    on_time: Decimal | None  # share of batches back by their due day
    rejection: Decimal | None


def batch_due(batch: le.BatchIn, order_due: date | None) -> date:
    return order_due or batch.on + timedelta(days=DEFAULT_TURNAROUND_DAYS)


def reliability(
    batches: Sequence[le.BatchIn], due_by_batch: dict[int, date], today: date
) -> Reliability:
    """Per karigar: on-time share over batches that are finished or already overdue,
    and the rejection share over all pieces handled."""
    judged = on_time = 0
    for b in batches:
        due = batch_due(b, due_by_batch.get(b.id))
        last = max((r.on for r in (*b.returns, *b.rejections, *b.handbacks)), default=None)
        if le.pending(b) == 0 and last is not None:
            judged += 1
            on_time += last <= due
        elif today > due:
            judged += 1  # still out and already late
    ratio = (Decimal(on_time) / judged).quantize(le.RATIO_PLACES) if judged else None
    rejected = le.rejection_rate(
        sum(le.returned(b) for b in batches), sum(le.rejected(b) for b in batches)
    )
    return Reliability(ratio, rejected)

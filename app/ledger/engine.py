"""Deterministic ledger maths: pending pieces, earnings, dues, rejection rates.

Pure functions over small frozen dataclasses. No database, no AI, no I/O, so every
rupee shown in the app can be traced to a line here and a test in tests/test_ledger.py.
All money is `Decimal` quantised to 0.01 (paise) with half-up rounding.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
RATIO_PLACES = Decimal("0.0001")
ZERO = Decimal("0")


class LedgerError(ValueError):
    """The numbers would not add up (e.g. more pieces back than were given)."""


def money(value: Decimal) -> Decimal:
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def normalize_item(item: str) -> str:
    """'Aari  Embroidery ' and 'aari embroidery' are the same item."""
    return " ".join(item.split()).casefold()


@dataclass(frozen=True)
class ReturnIn:
    pieces: int
    on: date


@dataclass(frozen=True)
class RejectionIn:
    pieces: int
    material_returned: bool
    on: date


@dataclass(frozen=True)
class BatchIn:
    id: int
    contractor_id: int
    item: str
    pieces_in: int
    rate: Decimal
    on: date
    returns: tuple[ReturnIn, ...] = ()
    rejections: tuple[RejectionIn, ...] = ()
    # Pieces given back unworked: they leave the batch but earn nothing and are not
    # rejections, so earnings and rejection % never see them.
    handbacks: tuple[ReturnIn, ...] = ()

    def __post_init__(self) -> None:
        if self.pieces_in <= 0:
            raise LedgerError("pieces_in must be positive")
        if self.rate < 0:
            raise LedgerError("rate cannot be negative")
        counts = [r.pieces for r in (*self.returns, *self.rejections, *self.handbacks)]
        if any(c <= 0 for c in counts):
            raise LedgerError("returned, rejected and handed back pieces must be positive")
        if sum(counts) > self.pieces_in:
            raise LedgerError("more pieces came back than were received")


@dataclass(frozen=True)
class PaymentIn:
    contractor_id: int
    amount: Decimal
    on: date
    deduction: Decimal = ZERO
    # A deduction she did not agree to stays visible but does not reduce what is due.
    deduction_agreed: bool = True

    def __post_init__(self) -> None:
        if self.amount < 0 or self.deduction < 0:
            raise LedgerError("payment and deduction cannot be negative")


def returned(batch: BatchIn) -> int:
    return sum(r.pieces for r in batch.returns)


def rejected(batch: BatchIn) -> int:
    return sum(r.pieces for r in batch.rejections)


def handed_back(batch: BatchIn) -> int:
    return sum(r.pieces for r in batch.handbacks)


def pending(batch: BatchIn) -> int:
    return batch.pieces_in - returned(batch) - rejected(batch) - handed_back(batch)


def accepted_out_of(total: int, rejected_pieces: int) -> int:
    """ "111 diye, jisme se 19 reject": the rejected pieces are inside the total, so 92
    were accepted. Raises when the part is bigger than the whole."""
    if total <= 0 or rejected_pieces < 0:
        raise LedgerError("pieces must be positive")
    if rejected_pieces > total:
        raise LedgerError("more rejected than given")
    return total - rejected_pieces


def is_open(batch: BatchIn) -> bool:
    return pending(batch) > 0


def check_can_add(batch: BatchIn, pieces: int) -> None:
    """Raise before saving a return/rejection that would exceed what is pending."""
    if pieces <= 0:
        raise LedgerError("pieces must be positive")
    if pieces > pending(batch):
        raise LedgerError(f"only {pending(batch)} pieces pending in batch {batch.id}")


def earned(batch: BatchIn, start: date | None = None, end: date | None = None) -> Decimal:
    """Accepted pieces x rate, optionally only for returns dated within [start, end]."""
    pieces = sum(
        r.pieces
        for r in batch.returns
        if (start is None or r.on >= start) and (end is None or r.on <= end)
    )
    return money(pieces * batch.rate)


def rejection_rate(returned_pieces: int, rejected_pieces: int) -> Decimal | None:
    """rejected / (returned + rejected); None when nothing has come back yet."""
    finished = returned_pieces + rejected_pieces
    if finished == 0:
        return None
    return (Decimal(rejected_pieces) / Decimal(finished)).quantize(
        RATIO_PLACES, rounding=ROUND_HALF_UP
    )


def batch_rejection_rate(batch: BatchIn) -> Decimal | None:
    return rejection_rate(returned(batch), rejected(batch))


@dataclass(frozen=True)
class ContractorSummary:
    pieces_in: int
    returned: int
    rejected: int
    pending: int
    earned: Decimal
    paid: Decimal
    agreed_deductions: Decimal
    disputed_deductions: Decimal
    due: Decimal
    rejection_rate: Decimal | None


def summarize(batches: Sequence[BatchIn], payments: Sequence[PaymentIn]) -> ContractorSummary:
    """Totals for one contractor. due = earned - paid - agreed deductions."""
    ret = sum(returned(b) for b in batches)
    rej = sum(rejected(b) for b in batches)
    total_earned = money(sum((earned(b) for b in batches), ZERO))
    paid = money(sum((p.amount for p in payments), ZERO))
    agreed = money(sum((p.deduction for p in payments if p.deduction_agreed), ZERO))
    disputed = money(sum((p.deduction for p in payments if not p.deduction_agreed), ZERO))
    return ContractorSummary(
        pieces_in=sum(b.pieces_in for b in batches),
        returned=ret,
        rejected=rej,
        pending=sum(pending(b) for b in batches),
        earned=total_earned,
        paid=paid,
        agreed_deductions=agreed,
        disputed_deductions=disputed,
        due=money(total_earned - paid - agreed),
        rejection_rate=rejection_rate(ret, rej),
    )


def _chronological(batches: Iterable[BatchIn]) -> list[BatchIn]:
    return sorted(batches, key=lambda b: (b.on, b.id))


def match_batch_fifo(
    batches: Iterable[BatchIn], item: str | None = None, pieces: int = 1
) -> BatchIn | None:
    """Oldest open batch (optionally of the named item) with room for `pieces`.

    Returns and rejections attach here. Skipping a batch that is too small means
    "180 wapas diye" goes to the new 200-piece batch, not an old one with 20 left.
    """
    wanted = normalize_item(item) if item else None
    for batch in _chronological(batches):
        if pending(batch) >= max(pieces, 1) and (
            wanted is None or normalize_item(batch.item) == wanted
        ):
            return batch
    return None


def latest_rate(batches: Iterable[BatchIn], contractor_id: int, item: str) -> Decimal | None:
    """Rate of the most recent batch for this contractor + item (the 'suggested' rate)."""
    wanted = normalize_item(item)
    same = [
        b
        for b in _chronological(batches)
        if b.contractor_id == contractor_id and normalize_item(b.item) == wanted
    ]
    return same[-1].rate if same else None


def earnings_between(batches: Iterable[BatchIn], start: date, end: date) -> Decimal:
    """Money earned from pieces returned within [start, end], across all batches."""
    return money(sum((earned(b, start, end) for b in batches), ZERO))

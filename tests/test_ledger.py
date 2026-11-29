from datetime import date
from decimal import Decimal as D

import pytest

from app.ledger import engine as e
from app.ledger.engine import BatchIn, LedgerError, PaymentIn, RejectionIn, ReturnIn
from tests.demo_case import RAMESH, RAMESH_BATCHES, RAMESH_PAYMENTS, SETHJI_BATCHES

DAY = date(2026, 11, 1)


def batch(pieces_in=100, rate="3.00", returns=(), rejections=(), id=1, on=DAY, item="Aari"):
    return BatchIn(
        id,
        RAMESH,
        item,
        pieces_in,
        D(rate),
        on,
        tuple(ReturnIn(n, on) for n in returns),
        tuple(RejectionIn(n, kept, on) for n, kept in rejections),
    )


# --- The demo case: these numbers are on stage, so they are pinned exactly. ---


def test_demo_rameshbhai_due_is_640() -> None:
    s = e.summarize(RAMESH_BATCHES, RAMESH_PAYMENTS)
    assert s.earned == D("1340.00")
    assert s.paid == D("700.00")
    assert s.due == D("640.00")
    assert (s.pieces_in, s.returned, s.rejected, s.pending) == (450, 410, 20, 20)


@pytest.mark.parametrize(
    ("index", "earned", "pending", "rejection"),
    [(0, "540.00", 0, "0.1000"), (1, "600.00", 0, "0.0000"), (2, "200.00", 20, "0.0000")],
)
def test_demo_per_batch(index: int, earned: str, pending: int, rejection: str) -> None:
    b = RAMESH_BATCHES[index]
    assert e.earned(b) == D(earned)
    assert e.pending(b) == pending
    assert e.batch_rejection_rate(b) == D(rejection)


def test_demo_contractor_rejection_rate() -> None:
    # 20 / (410 + 20)
    assert e.summarize(RAMESH_BATCHES, RAMESH_PAYMENTS).rejection_rate == D("0.0465")


def test_demo_november_earnings_exclude_sethji_october() -> None:
    all_batches = RAMESH_BATCHES + SETHJI_BATCHES
    assert e.earnings_between(all_batches, date(2026, 11, 1), date(2026, 11, 30)) == D("1340")
    assert e.earnings_between(all_batches, date(2026, 10, 1), date(2026, 10, 31)) == D("500")


# --- Core arithmetic ---


@pytest.mark.parametrize(
    ("pieces_in", "returns", "rejections", "pending"),
    [
        (100, (), (), 100),
        (100, (60, 20), (), 20),
        (100, (80,), ((20, True),), 0),
        (100, (), ((5, False), (5, True)), 90),
    ],
)
def test_pending(pieces_in, returns, rejections, pending) -> None:
    b = batch(pieces_in, returns=returns, rejections=rejections)
    assert e.pending(b) == pending
    assert e.is_open(b) is (pending > 0)


@pytest.mark.parametrize(
    ("rate", "returned", "expected"),
    [("3.00", 180, "540.00"), ("2.75", 3, "8.25"), ("0.333", 3, "1.00"), ("0.335", 1, "0.34")],
)
def test_earned_rounds_half_up_to_paise(rate, returned, expected) -> None:
    assert e.earned(batch(200, rate, returns=(returned,))) == D(expected)


def test_earned_within_window_uses_return_dates() -> None:
    b = BatchIn(
        1,
        RAMESH,
        "Aari",
        100,
        D("2"),
        date(2026, 10, 30),
        (ReturnIn(10, date(2026, 10, 31)), ReturnIn(20, date(2026, 11, 1))),
    )
    assert e.earned(b, start=date(2026, 11, 1)) == D("40.00")
    assert e.earned(b, end=date(2026, 10, 31)) == D("20.00")
    assert e.earned(b) == D("60.00")


@pytest.mark.parametrize(
    ("ret", "rej", "expected"),
    [(0, 0, None), (180, 20, D("0.1000")), (0, 5, D("1.0000")), (2, 1, D("0.3333"))],
)
def test_rejection_rate(ret, rej, expected) -> None:
    assert e.rejection_rate(ret, rej) == expected


def test_due_counts_only_agreed_deductions() -> None:
    payments = [
        PaymentIn(RAMESH, D("400"), DAY, deduction=D("100")),
        PaymentIn(RAMESH, D("50"), DAY, deduction=D("30"), deduction_agreed=False),
    ]
    s = e.summarize([batch(200, returns=(200,))], payments)
    assert (s.earned, s.paid, s.agreed_deductions, s.disputed_deductions) == (
        D("600.00"),
        D("450.00"),
        D("100.00"),
        D("30.00"),
    )
    assert s.due == D("50.00")


def test_overpayment_gives_negative_due() -> None:
    s = e.summarize([batch(10, returns=(10,))], [PaymentIn(RAMESH, D("50"), DAY)])
    assert s.due == D("-20.00")


def test_summary_of_nothing() -> None:
    s = e.summarize([], [])
    assert s.due == D("0.00")
    assert s.rejection_rate is None


# --- Batch matching and suggested rate ---


def test_fifo_picks_oldest_open_batch() -> None:
    closed = batch(10, returns=(10,), id=1, on=date(2026, 11, 1))
    newer = batch(10, id=3, on=date(2026, 11, 5))
    older = batch(10, id=2, on=date(2026, 11, 3))
    assert e.match_batch_fifo([newer, closed, older]) == older


def test_fifo_same_day_breaks_tie_by_id() -> None:
    a, b = batch(id=7), batch(id=5)
    assert e.match_batch_fifo([a, b]) == b


def test_fifo_filters_by_named_item_ignoring_case_and_spaces() -> None:
    aari = batch(id=1, item="Aari embroidery")
    zari = batch(id=2, item="Zari border", on=date(2026, 11, 2))
    assert e.match_batch_fifo([aari, zari], item="  zari  BORDER ") == zari


def test_fifo_skips_batches_too_small_for_the_pieces() -> None:
    small = batch(100, returns=(80,), id=1, on=date(2026, 11, 1))  # 20 pending
    big = batch(200, id=2, on=date(2026, 11, 5))
    assert e.match_batch_fifo([small, big], pieces=20) == small
    assert e.match_batch_fifo([small, big], pieces=200) == big
    assert e.match_batch_fifo([small, big], pieces=201) is None


def test_fifo_none_when_nothing_open() -> None:
    assert e.match_batch_fifo([batch(10, returns=(10,))]) is None
    assert e.match_batch_fifo([batch()], item="Papad") is None


def test_latest_rate_is_suggested_rate() -> None:
    assert e.latest_rate(RAMESH_BATCHES, RAMESH, "aari embroidery") == D("2.50")
    assert e.latest_rate(RAMESH_BATCHES, RAMESH, "Papad") is None
    assert e.latest_rate(RAMESH_BATCHES, 99, "Zari border") is None


# --- Guards: the ledger refuses numbers that cannot be true. ---


def test_check_can_add() -> None:
    b = batch(100, returns=(80,))
    e.check_can_add(b, 20)
    with pytest.raises(LedgerError, match="only 20 pieces pending"):
        e.check_can_add(b, 21)
    with pytest.raises(LedgerError):
        e.check_can_add(b, 0)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"pieces_in": 0},
        {"rate": "-1"},
        {"returns": (0,)},
        {"rejections": ((-1, True),)},
        {"pieces_in": 10, "returns": (8,), "rejections": ((3, True),)},
    ],
)
def test_invalid_batch_rejected(kwargs) -> None:
    with pytest.raises(LedgerError):
        batch(**kwargs)


@pytest.mark.parametrize(("amount", "deduction"), [("-1", "0"), ("10", "-5")])
def test_invalid_payment_rejected(amount, deduction) -> None:
    with pytest.raises(LedgerError):
        PaymentIn(RAMESH, D(amount), DAY, deduction=D(deduction))


def test_normalize_item() -> None:
    assert e.normalize_item("  Aari   Embroidery ") == "aari embroidery"

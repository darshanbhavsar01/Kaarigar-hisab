"""app/ledger/verify.py: which batches the contractor agreed to (pure, 100% covered)."""

import datetime as dt
from decimal import Decimal as D

from app.ledger import engine as le
from app.ledger.verify import (
    Verification,
    batch_fingerprint,
    batch_verification,
    fingerprint,
    verified_total,
)

DAY = dt.date(2026, 12, 1)


def batch(
    bid: int, returned: int = 0, rejected: int = 0, rate: str = "3", item: str = "Aari"
) -> le.BatchIn:
    rets = (le.ReturnIn(returned, DAY),) if returned else ()
    rejs = (le.RejectionIn(rejected, False, DAY),) if rejected else ()
    return le.BatchIn(bid, 1, item, 200, D(rate), DAY, rets, rejs)


def test_fingerprint_is_canonical_text() -> None:
    assert fingerprint(" Aari  Embroidery", DAY, 200, 180, 20, D("3")) == (
        "aari embroidery", "2026-12-01", "200", "180", "20", "3.00",
    )  # fmt: skip
    # The same numbers read back from stored JSON (strings) give the same fingerprint.
    assert fingerprint("aari embroidery", "2026-12-01", 200, 180, 20, "3.00") == fingerprint(
        "Aari Embroidery", DAY, 200, 180, 20, D("3.0")
    )


def test_unchanged_batch_is_verified() -> None:
    b = batch(1, returned=180, rejected=20)
    assert batch_verification([b], [{1: batch_fingerprint(b)}]) == {1: Verification.VERIFIED}


def test_changed_batch_is_flagged() -> None:
    agreed = {1: batch_fingerprint(batch(1, returned=100))}
    now = batch(1, returned=180)
    assert batch_verification([now], [agreed]) == {1: Verification.CHANGED}


def test_batch_never_shared() -> None:
    assert batch_verification([batch(2)], [{1: batch_fingerprint(batch(1))}]) == {
        2: Verification.NOT_SHARED
    }
    assert batch_verification([batch(2)], []) == {2: Verification.NOT_SHARED}


def test_any_agreed_snapshot_with_current_numbers_counts() -> None:
    old = {1: batch_fingerprint(batch(1, returned=100))}
    new = {1: batch_fingerprint(batch(1, returned=180))}
    assert batch_verification([batch(1, returned=180)], [old, new])[1] == Verification.VERIFIED


def test_verified_total_counts_only_verified_batches() -> None:
    a = batch(1, returned=180, rejected=20)  # 180 x 3 = 540
    b = batch(2, returned=50, rate="2")  # changed since agreed
    agreed = [{1: batch_fingerprint(a), 2: batch_fingerprint(batch(2, returned=10, rate="2"))}]
    assert verified_total([a, b], agreed) == D("540.00")
    assert verified_total([a, b], []) == D("0.00")

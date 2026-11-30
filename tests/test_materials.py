"""app/ledger/materials.py: material out with a batch (pure, 100% covered)."""

import datetime as dt
from decimal import Decimal as D

import pytest

from app.ledger import engine as le
from app.ledger import materials as lm

DAY = dt.date(2026, 12, 1)


def material(
    qty: str = "2", back: str = "0", settled: bool = False, batch: int = 1
) -> lm.MaterialIn:
    return lm.MaterialIn(7, batch, "Silk", "meter", D(qty), D(back), settled)


def batch(bid: int, pieces: int, back: int) -> le.BatchIn:
    rets = (le.ReturnIn(back, DAY),) if back else ()
    return le.BatchIn(bid, 2, "Aari", pieces, D("3"), DAY, rets, ())


def test_validation() -> None:
    with pytest.raises(le.LedgerError):
        material(qty="0")
    with pytest.raises(le.LedgerError):
        material(back="-1")
    with pytest.raises(le.LedgerError):
        material(back="3")


def test_outstanding_and_returns() -> None:
    assert lm.outstanding(material()) == D("2.00")
    assert lm.outstanding(material(back="0.5")) == D("1.50")
    assert lm.outstanding(material(back="0.5", settled=True)) == D("0")
    lm.check_return(material(back="0.5"), D("1.5"))
    with pytest.raises(le.LedgerError):
        lm.check_return(material(), D("0"))
    with pytest.raises(le.LedgerError):
        lm.check_return(material(back="0.5"), D("1.51"))


def test_unreturned_only_on_finished_work() -> None:
    batches = {1: batch(1, 20, 20), 2: batch(2, 20, 5)}
    items = [
        material(batch=1),  # work done, silk still out: flagged
        material(batch=2),  # work still out: not yet
        material(batch=1, back="2"),  # all back
        material(batch=1, settled=True),  # rest used
        material(batch=9),  # unknown batch
    ]
    assert lm.unreturned(items, batches) == [items[0]]

"""Save-time guards: a signed token is trusted only as far as the database agrees."""

import datetime as dt
from decimal import Decimal as D

import pytest
from sqlmodel import Session, select

from app.ledger.engine import LedgerError
from app.models import Contractor, VoiceLog, Worker
from app.seed import seed_demo
from app.services.compose import PendingEvent
from app.services.events import apply

TODAY = dt.date(2026, 12, 1)


@pytest.fixture
def demo(session: Session) -> tuple[Session, int, int]:
    worker = seed_demo(session, today=TODAY)
    log = VoiceLog(worker_id=worker.id, raw_text="x")
    session.add(log)
    session.commit()
    return session, worker.id, log.id


def pending(log_id: int, **kw) -> PendingEvent:
    return PendingEvent(log_id=log_id, **({"kind": "payment", "amount": D("10")} | kw))


def test_log_of_another_worker_is_refused(demo) -> None:
    session, _, log_id = demo
    other = Worker(name="Asha")
    session.add(other)
    session.commit()
    with pytest.raises(LedgerError):
        apply(session, other.id, pending(log_id, contractor_id=1), True, TODAY)
    with pytest.raises(LedgerError):
        apply(session, other.id, pending(9999, contractor_id=1), True, TODAY)


def test_contractor_of_another_worker_is_refused(demo) -> None:
    session, worker_id, log_id = demo
    other = Worker(name="Other")
    session.add(other)
    session.commit()
    stranger = Contractor(worker_id=other.id, name="Stranger")
    session.add(stranger)
    session.commit()
    with pytest.raises(LedgerError):
        apply(session, worker_id, pending(log_id, contractor_id=stranger.id), True, TODAY)


def test_missing_contractor_is_refused(demo) -> None:
    session, worker_id, log_id = demo
    with pytest.raises(LedgerError):
        apply(session, worker_id, pending(log_id, new_contractor="  "), True, TODAY)


def test_new_contractor_with_existing_name_is_reused(demo) -> None:
    session, worker_id, log_id = demo
    cid = apply(session, worker_id, pending(log_id, new_contractor="sethji"), True, TODAY)
    names = [c.name for c in session.exec(select(Contractor))]
    assert names.count("Sethji") == 1 and cid == 2


def test_unknown_batch_is_refused(demo) -> None:
    session, worker_id, log_id = demo
    event = pending(log_id, kind="work_returned", contractor_id=1, batch_id=999, pieces=1)
    with pytest.raises(LedgerError):
        apply(session, worker_id, event, True, TODAY)

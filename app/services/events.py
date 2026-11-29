"""Writes a confirmed event to the database. The only place ledger rows are created."""

import datetime as dt

from sqlmodel import Session, select

from app.ledger import engine as le
from app.models import Batch, Contractor, Payment, Rejection, ReturnEntry, VoiceLog, WorkDay
from app.services.compose import PendingEvent
from app.services.ledger_view import ContractorLedger, load_ledgers


class AlreadySaved(Exception):
    """The same sentence was confirmed twice (double tap); nothing is written again."""


def apply(
    session: Session, worker_id: int, pending: PendingEvent, deduction_agreed: bool, today: dt.date
) -> int:
    """Save the event and return its contractor id. Re-checks every guard before writing."""
    log = session.get(VoiceLog, pending.log_id)
    if log is None or log.worker_id != worker_id:
        raise le.LedgerError("unknown voice log")
    if log.confirmed:
        raise AlreadySaved
    ledgers = {x.id: x for x in load_ledgers(session, worker_id)}
    contractor_id = _contractor_id(session, worker_id, pending, ledgers)
    match pending.kind:
        case "material_received":
            session.add(Batch(
                contractor_id=contractor_id, item=pending.item or "", pieces_in=pending.pieces,
                rate_per_piece=pending.rate, date=today,
            ))  # fmt: skip
        case "payment":
            session.add(Payment(
                contractor_id=contractor_id, amount=pending.amount, date=today,
                deduction_amount=pending.deduction, deduction_reason=pending.deduction_reason,
                deduction_agreed=deduction_agreed,
            ))  # fmt: skip
        case _:
            _add_work(session, ledgers[contractor_id], pending, today)
    _mark_work_day(session, worker_id, today)
    log.confirmed = True
    session.add(log)
    session.commit()
    return contractor_id


def _contractor_id(
    session: Session, worker_id: int, pending: PendingEvent, ledgers: dict[int, ContractorLedger]
) -> int:
    if pending.contractor_id is not None:
        if pending.contractor_id not in ledgers:
            raise le.LedgerError("contractor does not belong to this worker")
        return pending.contractor_id
    name = (pending.new_contractor or "").strip()
    if not name:
        raise le.LedgerError("no contractor")
    # Reuse an exact same-name contractor instead of creating a duplicate.
    for ledger in ledgers.values():
        if ledger.contractor.name.casefold() == name.casefold():
            return ledger.id
    contractor = Contractor(worker_id=worker_id, name=name)
    session.add(contractor)
    session.flush()
    assert contractor.id is not None
    return contractor.id


def _add_work(
    session: Session, ledger: ContractorLedger, pending: PendingEvent, today: dt.date
) -> None:
    batch = next((b for b in ledger.batch_inputs() if b.id == pending.batch_id), None)
    if batch is None:
        raise le.LedgerError("batch not found")
    le.check_can_add(batch, pending.pieces + pending.rejected_pieces)
    if pending.pieces:
        session.add(ReturnEntry(batch_id=batch.id, pieces_returned=pending.pieces, date=today))
    if pending.rejected_pieces:
        session.add(Rejection(
            batch_id=batch.id, pieces=pending.rejected_pieces, date=today,
            material_returned=bool(pending.material_returned),
        ))  # fmt: skip


def _mark_work_day(session: Session, worker_id: int, today: dt.date) -> None:
    exists = session.exec(
        select(WorkDay).where(WorkDay.worker_id == worker_id, WorkDay.date == today)
    ).first()
    if exists is None:
        session.add(WorkDay(worker_id=worker_id, date=today))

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
    """Save one event and return its contractor id."""
    return apply_many(session, worker_id, pending.log_id, [(pending, deduction_agreed)], today)[0]


def apply_many(
    session: Session, worker_id: int, log_id: int, items: list[tuple[PendingEvent, bool]],
    today: dt.date,
) -> list[int]:  # fmt: skip
    """Save every confirmed action of one sentence, all or nothing, in spoken order, and
    return their contractor ids. Each action re-checks every guard against the ledger as
    it stands after the actions before it; the caller rolls back on LedgerError."""
    log = session.get(VoiceLog, log_id)
    if log is None or log.worker_id != worker_id:
        raise le.LedgerError("unknown voice log")
    if log.confirmed:
        raise AlreadySaved
    contractors: dict[int, int] = {}  # placeholder id -> real id (see stack.placeholder)
    batches: dict[int, int] = {}
    saved = []
    for pending, deduction_agreed in items:
        real = _real_ids(pending, contractors, batches)
        ledgers = {x.id: x for x in load_ledgers(session, worker_id)}
        contractor_id, batch_id = _apply_one(
            session, worker_id, real, deduction_agreed, today, ledgers
        )
        contractors[-(pending.slot + 1)] = contractor_id
        if batch_id is not None:
            batches[-(pending.slot + 1)] = batch_id
        saved.append(contractor_id)
    log.confirmed = True
    session.add(log)
    session.commit()
    return saved


def _real_ids(
    pending: PendingEvent, contractors: dict[int, int], batches: dict[int, int]
) -> PendingEvent:
    """Swap placeholder ids (from an earlier action in the same sentence) for real ones.
    A placeholder whose action was removed from the sheet cannot be saved."""
    update: dict[str, object] = {}
    if pending.contractor_id is not None and pending.contractor_id < 0:
        if pending.contractor_id not in contractors:
            raise le.LedgerError("depends on a removed action")
        update["contractor_id"] = contractors[pending.contractor_id]
    if pending.batch_id is not None and pending.batch_id < 0:
        if pending.batch_id not in batches:
            raise le.LedgerError("depends on a removed action")
        update["batch_id"] = batches[pending.batch_id]
    return pending.model_copy(update=update) if update else pending


def _apply_one(
    session: Session, worker_id: int, pending: PendingEvent, deduction_agreed: bool,
    today: dt.date, ledgers: dict[int, ContractorLedger],
) -> tuple[int, int | None]:  # fmt: skip
    """Write one action; returns (contractor id, id of a new batch or None)."""
    when = pending.date or today
    if when > today:
        raise le.LedgerError("date in the future")
    contractor_id = _contractor_id(session, worker_id, pending, ledgers)
    batch_id = None
    match pending.kind:
        case "material_received":
            batch = Batch(
                contractor_id=contractor_id, item=pending.item or "", pieces_in=pending.pieces,
                rate_per_piece=pending.rate, date=when,
            )  # fmt: skip
            session.add(batch)
            session.flush()
            batch_id = batch.id
        case "payment":
            session.add(Payment(
                contractor_id=contractor_id, amount=pending.amount, date=when,
                deduction_amount=pending.deduction, deduction_reason=pending.deduction_reason,
                deduction_agreed=deduction_agreed,
            ))  # fmt: skip
        case _:
            _add_work(session, ledgers[contractor_id], pending, when)
    session.flush()
    _mark_work_day(session, worker_id, when)
    return contractor_id, batch_id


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

"""Writes a confirmed event to the database. The only place ledger rows are created."""

import datetime as dt

from sqlmodel import Session, select

from app.ledger import engine as le
from app.ledger import materials as lm
from app.models import (
    Batch,
    Contractor,
    CustomerOrder,
    HandBack,
    MaterialIssue,
    OrderCost,
    Payment,
    Rejection,
    ReturnEntry,
    VoiceLog,
    WorkDay,
    name_key,
)
from app.services.compose import PendingEvent
from app.services.duplicates import is_repeat
from app.services.ledger_view import ContractorLedger, load_ledgers


class AlreadySaved(Exception):
    """The same sentence was confirmed twice (double tap); nothing is written again."""


class RepeatEntry(le.LedgerError):
    """This entry is already in her book (same person, numbers and day) and she did not
    say it is a new one. `slot` is its position in the sentence."""

    def __init__(self, slot: int) -> None:
        super().__init__(f"entry {slot + 1} is already saved")
        self.slot = slot


def apply(
    session: Session, worker_id: int, pending: PendingEvent, deduction_agreed: bool, today: dt.date
) -> int:
    """Save one event and return its contractor id."""
    return apply_many(session, worker_id, pending.log_id, [(pending, deduction_agreed)], today)[0]


def apply_many(
    session: Session, worker_id: int, log_id: int, items: list[tuple[PendingEvent, bool]],
    today: dt.date, again: frozenset[int] = frozenset(),
) -> list[int]:  # fmt: skip
    """Save every confirmed action of one sentence, all or nothing, in spoken order, and
    return their contractor ids. Each action re-checks every guard against the ledger as
    it stands after the actions before it; the caller rolls back on LedgerError.
    `again`: slots she marked as a new entry although the same one is already saved."""
    log = session.get(VoiceLog, log_id)
    if log is None or log.worker_id != worker_id:
        raise le.LedgerError("unknown voice log")
    if log.confirmed:
        raise AlreadySaved
    # Per field: placeholder id (see stack.placeholder) -> the real id saved for it.
    made: dict[str, dict[int, int]] = {f: {} for f in PLACEHOLDER_FIELDS}
    saved = []
    for pending, deduction_agreed in items:
        real = _real_ids(pending, made)
        ledgers = {x.id: x for x in load_ledgers(session, worker_id)}
        if real.slot not in again and is_repeat(real, list(ledgers.values()), today):
            raise RepeatEntry(real.slot)
        created = _apply_one(session, worker_id, real, deduction_agreed, today, ledgers)
        for field_name, real_id in created.items():
            made[field_name][-(pending.slot + 1)] = real_id
        saved.append(created["contractor_id"])
    log.confirmed = True
    session.add(log)
    session.commit()
    return saved


PLACEHOLDER_FIELDS = ("contractor_id", "batch_id", "order_id", "material_id")


def _real_ids(pending: PendingEvent, made: dict[str, dict[int, int]]) -> PendingEvent:
    """Swap placeholder ids (from an earlier action in the same sentence) for real ones.
    A placeholder whose action was removed from the sheet cannot be saved."""
    update: dict[str, object] = {}
    for field_name in PLACEHOLDER_FIELDS:
        value = getattr(pending, field_name)
        if value is not None and value < 0:
            if value not in made[field_name]:
                raise le.LedgerError("depends on a removed action")
            update[field_name] = made[field_name][value]
    return pending.model_copy(update=update) if update else pending


def _apply_one(
    session: Session, worker_id: int, pending: PendingEvent, deduction_agreed: bool,
    today: dt.date, ledgers: dict[int, ContractorLedger],
) -> dict[str, int]:  # fmt: skip
    """Write one action; returns the ids it made (contractor, and a batch or order)."""
    when = pending.date or today
    if when > today:
        raise le.LedgerError("date in the future")
    _check_order(session, worker_id, pending.order_id)
    contractor_id = _contractor_id(session, worker_id, pending, ledgers)
    created = {"contractor_id": contractor_id}
    match pending.kind:
        case "material_received":
            batch = Batch(
                contractor_id=contractor_id, item=pending.item or "", pieces_in=pending.pieces,
                rate_per_piece=pending.rate, date=when, order_id=pending.order_id,
            )  # fmt: skip
            created["batch_id"] = _saved_id(session, batch)
        case "payment":
            session.add(Payment(
                contractor_id=contractor_id, amount=pending.amount, date=when,
                deduction_amount=pending.deduction, deduction_reason=pending.deduction_reason,
                deduction_agreed=deduction_agreed, order_id=pending.order_id,
            ))  # fmt: skip
        case "order_created" | "order_cost":
            created |= _add_order_event(session, worker_id, contractor_id, pending, when)
        case "material_issued" | "material_back":
            created |= _add_material(session, ledgers[contractor_id], pending, when)
        case _:
            _add_work(session, ledgers[contractor_id], pending, when)
    session.flush()
    _mark_work_day(session, worker_id, when)
    return created


def _add_material(
    session: Session, karigar: ContractorLedger, pending: PendingEvent, when: dt.date
) -> dict[str, int]:
    """Material out with one of his batches, or some of it back."""
    if pending.quantity is None:
        raise le.LedgerError("no quantity")
    if pending.kind == "material_issued":
        if pending.batch_id not in {b.id for b in karigar.batches}:
            raise le.LedgerError("batch not found")
        issue = MaterialIssue(
            batch_id=pending.batch_id, material=pending.material or "", unit=pending.unit,
            quantity=pending.quantity, date=when,
        )  # fmt: skip
        lm.MaterialIn(0, issue.batch_id, issue.material, issue.unit, issue.quantity, le.ZERO)
        return {"material_id": _saved_id(session, issue)}
    found = next((m for m in karigar.materials if m.id == pending.material_id), None)
    current = next((m for m in karigar.material_inputs() if m.id == pending.material_id), None)
    if found is None or current is None:
        raise le.LedgerError("material not found")
    lm.check_return(current, pending.quantity)
    found.returned_quantity = le.money(found.returned_quantity + pending.quantity)
    session.add(found)
    return {}


def _saved_id(session: Session, row: Batch | CustomerOrder | MaterialIssue) -> int:
    session.add(row)
    session.flush()
    assert row.id is not None
    return row.id


def _check_order(session: Session, worker_id: int, order_id: int | None) -> None:
    if order_id is None:
        return
    order = session.get(CustomerOrder, order_id)
    if order is None or order.worker_id != worker_id:
        raise le.LedgerError("order does not belong to this worker")


def _add_order_event(
    session: Session, worker_id: int, buyer_id: int, pending: PendingEvent, when: dt.date
) -> dict[str, int]:
    if pending.kind == "order_cost":
        assert pending.order_id is not None and pending.amount is not None
        session.add(OrderCost(order_id=pending.order_id, amount=pending.amount, date=when,
                              description=pending.description or ""))  # fmt: skip
        return {}
    if pending.due is None or pending.rate is None or pending.pieces <= 0:
        raise le.LedgerError("incomplete order")
    order = CustomerOrder(
        worker_id=worker_id, buyer_id=buyer_id, item=pending.item or "",
        quantity=pending.pieces, sell_rate=pending.rate, due_date=pending.due, created_at=when,
    )  # fmt: skip
    return {"order_id": _saved_id(session, order)}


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
    # Reuse a same-name contractor of the same kind ("Ramesh bhai" = "Rameshbhai")
    # instead of a duplicate; the database refuses a second one anyway.
    for ledger in ledgers.values():
        same = ledger.contractor.name_key == name_key(name)
        if same and ledger.kind == pending.new_kind:
            return ledger.id
    contractor = Contractor(worker_id=worker_id, name=name, kind=pending.new_kind)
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
    if pending.kind == "work_handed_back":
        session.add(HandBack(batch_id=batch.id, pieces=pending.pieces, date=today))
        return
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


def settle_material(session: Session, worker_id: int, material_id: int, today: dt.date) -> int:
    """He says the rest of this material was used in the work: it stops being "out".
    Returns the karigar's id; raises LedgerError for someone else's or unknown row."""
    for ledger in load_ledgers(session, worker_id):
        for m in ledger.materials:
            if m.id == material_id:
                m.settled_at = m.settled_at or today
                session.add(m)
                session.commit()
                return ledger.id
    raise le.LedgerError("material not found")

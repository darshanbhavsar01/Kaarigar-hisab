"""Is this entry already in her book? The same sentence said twice must not count twice.

An entry repeats an earlier one when it is the same kind, for the same contractor (or
batch), with the same numbers, on the same day. Two real ₹100 payments on one day do
happen, so a repeat is not silently dropped: the confirm sheet says so and the entry
saves only if she ticks "this is a new entry" (events.apply_many re-checks it).
"""

import datetime as dt

from app.ledger import engine as le
from app.services.compose import PendingEvent
from app.services.ledger_view import ContractorLedger

Key = tuple[object, ...]


def _keys(x: ContractorLedger) -> set[Key]:
    """Every saved row of one person, in the same shape as `entry_keys` below."""
    keys: set[Key] = set()
    for b in x.batches:
        keys.add(("received", le.normalize_item(b.item), b.pieces_in, le.money(b.rate_per_piece),
                  b.date))  # fmt: skip
    keys |= {("returned", r.batch_id, r.pieces_returned, r.date) for r in x.returns}
    keys |= {("rejected", r.batch_id, r.pieces, r.date) for r in x.rejections}
    keys |= {("handed_back", h.batch_id, h.pieces, h.date) for h in x.handbacks}
    for p in x.payments:
        keys.add(("payment", le.money(p.amount), le.money(p.deduction_amount), p.date))
    keys |= {("order", o.item.casefold(), o.quantity, o.created_at) for o in x.orders}
    keys |= {("cost", c.order_id, le.money(c.amount), c.date) for c in x.costs}
    return keys


def entry_keys(p: PendingEvent, today: dt.date) -> set[Key]:
    """The rows this entry would write (a return with rejections writes two)."""
    when = p.date or today
    match p.kind:
        case "material_received":
            rate = le.money(p.rate or le.ZERO)
            return {("received", le.normalize_item(p.item or ""), p.pieces, rate, when)}
        case "payment":
            return {("payment", le.money(p.amount or le.ZERO), le.money(p.deduction), when)}
        case "work_handed_back":
            return {("handed_back", p.batch_id, p.pieces, when)}
        case "work_returned" | "rejected":
            keys: set[Key] = set()
            if p.pieces:
                keys.add(("returned", p.batch_id, p.pieces, when))
            if p.rejected_pieces:
                keys.add(("rejected", p.batch_id, p.rejected_pieces, when))
            return keys
        case "order_created":
            return {("order", (p.item or "").casefold(), p.pieces, when)}
        case "order_cost":
            return {("cost", p.order_id, le.money(p.amount or le.ZERO), when)}
    return set()  # material movements add up by design (20 m, then 20 m more)


def is_repeat(p: PendingEvent, ledgers: list[ContractorLedger], today: dt.date) -> bool:
    """True when every row this entry writes is already saved for that person."""
    person = next((x for x in ledgers if x.id == p.contractor_id), None)
    wanted = entry_keys(p, today)
    return person is not None and bool(wanted) and wanted <= _keys(person)

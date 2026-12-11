"""Karkhana mode: his sentence -> ONE of a question, an event ready to confirm, a notice.

Same rules as compose.py (never guess, one question at a time); this module only adds
orders, buyers and karigars. Work given to a karigar is the same Batch as work she
takes from a contractor, so it reuses compose's resolvers with his wording.
"""

import datetime as dt

from app import clock
from app.i18n import Strings, format_date
from app.i18n.numbers import format_qty
from app.ledger import engine as le
from app.ledger import materials as lm
from app.models import CustomerOrder
from app.services import compose, dates
from app.services.compose import Ask, Chip, Draft, Notice, Outcome, PendingEvent, Ready
from app.services.ledger_view import ContractorLedger

# What the extractor writes in order_ref for "ismein se" / "iske liye".
THIS_ORDER = {"this", "is", "ismein se", "iske liye", "aa", "aama thi"}


def _words(t: Strings, who: str) -> Strings:
    """compose's questions, asked about a karigar or a buyer instead of a seth."""
    ask = t[f"ask_{who}"]
    extra = {"ask_contractor": ask, "ask_which_contractor": ask, "ask_contractor_unknown": ask}
    if who == "karigar":
        extra["err_nothing_open"] = t["err_nothing_with_karigar"]
    return {**t, **extra}


def resolve(
    draft: Draft, ledgers: list[ContractorLedger], t: Strings, today: dt.date | None = None
) -> Outcome:
    today = today or clock.today()
    karigars = [x for x in ledgers if x.kind == "karigar"]
    buyers = [x for x in ledgers if x.kind == "buyer"]
    match draft.event.event_type:
        case "order_created":
            outcome = _order(draft, buyers, t, today)
        case "work_given" | "material_received":
            outcome = _work_given(draft, karigars, buyers, t)
        case "work_returned" | "rejected" | "work_handed_back":
            outcome = compose._work(draft, karigars, _words(t, "karigar"))
        case "payment":
            outcome = _kind(compose._payment(draft, karigars, _words(t, "karigar")), "karigar")
        case "payment_received":
            outcome = _money_in(draft, buyers, t)
        case "order_cost":
            outcome = _cost(draft, buyers, t)
        case "material_issued":
            outcome = _material_out(draft, karigars, t)
        case "material_back":
            outcome = _material_in(draft, karigars, t)
        case _:
            return Notice(t["err_not_understood"])
    return compose.finish_date(draft, outcome, t, today)


def _kind(outcome: Outcome, kind: str) -> Outcome:
    """A contractor row created by this event is a karigar or a buyer."""
    if isinstance(outcome, Ready):
        return Ready(outcome.pending.model_copy(update={"new_kind": kind}))
    return outcome


def _as_buyer(draft: Draft) -> Draft:
    """compose.pick_contractor reads contractor_name; for buyers it is buyer_name."""
    name = draft.event.buyer_name or draft.event.contractor_name
    return draft.model_copy(update={"event": draft.event.model_copy(
        update={"contractor_name": name})})  # fmt: skip


def _open_orders(buyers: list[ContractorLedger]) -> list[CustomerOrder]:
    return [o for b in buyers for o in b.orders if o.closed_at is None]


def _order_chips(orders: list[CustomerOrder], buyers: list[ContractorLedger]) -> tuple[Chip, ...]:
    names = {b.id: b.contractor.name for b in buyers}
    return tuple(
        Chip(f"{names.get(o.buyer_id, '')} · {o.item} {o.quantity}", str(o.id)) for o in orders[-4:]
    )


def link_order(
    draft: Draft, buyers: list[ContractorLedger], t: Strings, required: bool = False
) -> CustomerOrder | Ask | None:
    """Which order this belongs to. A chip he tapped wins; then "ismein se" or an order
    created earlier in the same sentence; then a named buyer's only open order. Never a
    guess: two candidates -> ask; nothing and `required` -> ask."""
    orders = _open_orders(buyers)
    if draft.order_id is not None:
        chosen = [o for o in orders if o.id == draft.order_id]
        if chosen:
            return chosen[0]
    ref = (draft.event.order_ref or "").strip()
    same_sentence = [o for o in orders if (o.id or 0) < 0]
    if same_sentence and (not ref or ref.casefold() in THIS_ORDER):
        return same_sentence[-1]
    pool = orders
    if ref and ref.casefold() not in THIS_ORDER:
        hits = {b.id for b in compose.fuzzy_contractors(ref, buyers)}
        pool = [o for o in orders if o.buyer_id in hits]
    if draft.event.item:
        pool = [o for o in pool if compose.snap_item(draft.event.item, [o.item]) == o.item] or pool
    if ref and len(pool) == 1:
        return pool[0]
    if (ref or required) and orders:
        return Ask("order_id", t["ask_order"], _order_chips(pool or orders, buyers))
    return None


def _order(draft: Draft, buyers: list[ContractorLedger], t: Strings, today: dt.date) -> Outcome:
    who = compose.pick_contractor(_as_buyer(draft), buyers, buyers, _words(t, "buyer"), True)
    if isinstance(who, Ask):
        return who
    ledger = who if isinstance(who, ContractorLedger) else None
    ev = draft.event
    if not ev.pieces or ev.pieces <= 0:
        return Ask("pieces", t["ask_quantity"])
    if not ev.item:
        return Ask("item", t["ask_item"])
    if not ev.rate_per_piece or ev.rate_per_piece <= 0:
        return Ask("rate", t["ask_sell_rate"])
    due = dates.resolve_due(ev.due_said, today)
    if due is None:
        days = ((t["due_in_2"], 2), (t["due_in_7"], 7), (t["due_in_14"], 14))
        chips = tuple(Chip(k, (today + dt.timedelta(days=n)).isoformat()) for k, n in days)
        return Ask("due", t["ask_due"], chips)
    known = [o.item for o in ledger.orders] if ledger else []
    return Ready(PendingEvent(
        kind="order_created", log_id=draft.log_id, pieces=ev.pieces,
        item=compose.snap_item(ev.item, known), rate=compose.to_money(ev.rate_per_piece),
        due=due, contractor_id=ledger.id if ledger else None,
        new_contractor=None if ledger else str(who), new_kind="buyer",
    ))  # fmt: skip


def _work_given(
    draft: Draft, karigars: list[ContractorLedger], buyers: list[ContractorLedger], t: Strings
) -> Outcome:
    order = link_order(draft, buyers, t)
    if isinstance(order, Ask):
        return order
    if order is not None and not draft.event.item:  # "ismein se 30 Sunita ko": the order's item
        event = draft.event.model_copy(update={"item": order.item})
        draft = draft.model_copy(update={"event": event})
    outcome = _kind(compose._received(draft, karigars, _words(t, "karigar")), "karigar")
    if isinstance(outcome, Ready) and order is not None:
        return Ready(outcome.pending.model_copy(update={"order_id": order.id}))
    return outcome


def _money_in(draft: Draft, buyers: list[ContractorLedger], t: Strings) -> Outcome:
    who = compose.pick_contractor(_as_buyer(draft), buyers, buyers, _words(t, "buyer"), True)
    if isinstance(who, Ask):
        return who
    ledger = who if isinstance(who, ContractorLedger) else None
    order = link_order(draft, buyers, t) if ledger is None or ledger.orders else None
    if isinstance(order, Ask):
        return order
    amount = draft.event.amount
    if not amount or amount <= 0:
        return Ask("amount", t["ask_amount_in"])
    return Ready(PendingEvent(
        kind="payment", log_id=draft.log_id, amount=compose.to_money(amount),
        contractor_id=ledger.id if ledger else None, new_contractor=None if ledger else str(who),
        new_kind="buyer", order_id=order.id if order else None,
    ))  # fmt: skip


def _cost(draft: Draft, buyers: list[ContractorLedger], t: Strings) -> Outcome:
    if not _open_orders(buyers):
        return Notice(t["err_no_orders"])
    order = link_order(draft, buyers, t, required=True)
    if order is None or isinstance(order, Ask):
        return order or Notice(t["err_no_orders"])
    amount = draft.event.amount
    if not amount or amount <= 0:
        return Ask("amount", t["ask_cost"])
    what = (draft.event.description or draft.event.item or "").strip()[:60] or None
    return Ready(PendingEvent(
        kind="order_cost", log_id=draft.log_id, amount=compose.to_money(amount),
        order_id=order.id, contractor_id=order.buyer_id, description=what,
    ))  # fmt: skip


# Material given out with a batch, and leftover material coming back.


def _open_batches(x: ContractorLedger) -> list[le.BatchIn]:
    return [b for b in x.batch_inputs() if le.pending(b) > 0]


def _batch_chip(b: le.BatchIn, t: Strings) -> Chip:
    label = f"{b.item} · {format_date(b.on, t['_lang'])} · {le.pending(b)}"
    return Chip(label, str(b.id))


def _material_batch(draft: Draft, who: ContractorLedger, t: Strings) -> le.BatchIn | Ask | Notice:
    """The batch the material goes with: a tapped chip, then work given to the same
    karigar earlier in this sentence, then her only open batch (of the item said)."""
    batches = _open_batches(who)
    chosen = [b for b in batches if b.id == draft.batch_id]
    if chosen:
        return chosen[0]
    if not batches:
        return Notice(t["err_no_open_batch"].format(contractor=who.contractor.name))
    fresh = [b for b in batches if b.id < 0]
    if fresh:
        return fresh[-1]
    if draft.event.item:
        same = [b for b in batches if compose.snap_item(draft.event.item, [b.item]) == b.item]
        batches = same or batches
    if len(batches) == 1:
        return batches[0]
    return Ask("batch_id", t["ask_which_batch"], tuple(_batch_chip(b, t) for b in batches[-4:]))


def _material_out(draft: Draft, karigars: list[ContractorLedger], t: Strings) -> Outcome:
    pool = [x for x in karigars if _open_batches(x)]
    if not pool:
        return Notice(t["err_no_batch_for_material"])
    who = compose.pick_contractor(draft, karigars, pool, _words(t, "karigar"), allow_new=False)
    if isinstance(who, Ask):
        return who
    assert isinstance(who, ContractorLedger)
    batch = _material_batch(draft, who, t)
    if not isinstance(batch, le.BatchIn):
        return batch
    ev = draft.event
    if not ev.material:
        return Ask("material", t["ask_material_name"])
    if not ev.quantity or ev.quantity <= 0:
        return Ask("quantity", t["ask_material_qty"])
    known = [m.material for x in karigars for m in x.materials]
    return Ready(PendingEvent(
        kind="material_issued", log_id=draft.log_id, contractor_id=who.id, batch_id=batch.id,
        item=batch.item, material=compose.snap_item(ev.material, known),
        quantity=compose.to_money(ev.quantity), unit=(ev.unit or "").strip()[:20],
    ))  # fmt: skip


def _still_out(x: ContractorLedger) -> list[lm.MaterialIn]:
    return [m for m in x.material_inputs() if lm.outstanding(m) > 0]


def _which_material(draft: Draft, who: ContractorLedger, t: Strings) -> lm.MaterialIn | Ask:
    out = _still_out(who)
    chosen = [m for m in out if m.id == draft.material_id]
    if chosen:
        return chosen[0]
    if draft.event.material:
        named = draft.event.material
        out = [m for m in out if compose.snap_item(named, [m.material]) == m.material] or out
    if len(out) == 1:
        return out[0]
    chips = tuple(
        Chip(f"{m.material} {format_qty(lm.outstanding(m))} {m.unit}".strip(), str(m.id))
        for m in out[-4:]
    )
    return Ask("material_id", t["ask_which_material"], chips)


def _material_in(draft: Draft, karigars: list[ContractorLedger], t: Strings) -> Outcome:
    pool = [x for x in karigars if _still_out(x)]
    if not pool:
        return Notice(t["err_no_material_out"])
    who = compose.pick_contractor(draft, karigars, pool, _words(t, "karigar"), allow_new=False)
    if isinstance(who, Ask):
        return who
    assert isinstance(who, ContractorLedger)
    if not _still_out(who):
        return Notice(t["err_no_material_out"])
    m = _which_material(draft, who, t)
    if isinstance(m, Ask):
        return m
    left = lm.outstanding(m)
    if not draft.event.quantity or draft.event.quantity <= 0:
        chip = Chip(f"{format_qty(left)} {m.unit}".strip(), str(left))
        return Ask("quantity", t["ask_material_back_qty"], (chip,))
    quantity = compose.to_money(draft.event.quantity)
    if quantity > left:
        n, what = format_qty(left), m.material
        return Notice(t["err_material_too_much"].format(n=n, unit=m.unit, material=what), "warning")
    return Ready(PendingEvent(
        kind="material_back", log_id=draft.log_id, contractor_id=who.id, batch_id=m.batch_id,
        material_id=m.id, material=m.material, quantity=quantity, unit=m.unit,
    ))  # fmt: skip

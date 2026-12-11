"""Several entries in one breath ("200 piece liye, kal ke 150 wapas, 500 mile").

Each action goes through the same compose.resolve as a single sentence, in the order she
said them. After an action is ready, it is applied to an in-memory copy of the ledgers
(nothing touches the database), so the next action sees it: a batch taken in action 1
can receive the return in action 2. Records created that way get placeholder ids
(negative numbers) that events.apply_many swaps for real ids when she confirms.
"""

import dataclasses
import datetime as dt
import re
from dataclasses import dataclass

from pydantic import BaseModel

from app import clock
from app.i18n import Strings
from app.i18n.date_words import DIGITS
from app.i18n.number_words import parse_spoken_number
from app.ledger.engine import ZERO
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
)
from app.schemas import ParsedEvent
from app.services import compose, dates, karkhana_compose
from app.services.compose import Ask, Draft, Notice, PendingEvent, Ready
from app.services.ledger_view import ContractorLedger

NUMBER = re.compile(r"\d+(?:\.\d+)?")


class Stack(BaseModel):
    """The actions of one sentence while questions are being answered (signed token)."""

    text: str
    log_id: int
    drafts: list[Draft]
    asking: int = 0  # which action the open question is about
    asking_field: str = ""
    # She also asked a question in this sentence; it is not answered on the sheet.
    question_skipped: bool = False
    # "photo": rows read from a register page. Typed answers are then read for the asked
    # field only (there is no sentence to extract again).
    source: str = "voice"
    rows_cut: int = 0  # register rows left out beyond the limit


class PendingStack(BaseModel):
    """Every resolved action, carried in the signed confirm token until she says yes."""

    log_id: int
    items: list[PendingEvent]


@dataclass(frozen=True)
class Step:
    pending: PendingEvent
    ledgers: list[ContractorLedger]  # as they stand before this action


@dataclass(frozen=True)
class StackAsk:
    ask: Ask
    index: int
    total: int


@dataclass(frozen=True)
class StackReady:
    steps: list[Step]
    final: list[ContractorLedger]  # as they would stand after every action (for margins)


StackOutcome = StackAsk | StackReady | Notice


CHOICES = ("contractor_id", "order_id", "batch_id", "material_id")
# Questions answered with a number: the Ask screen shows a number pad, and the answer
# is read in Python (number_words), never sent back to the AI.
NUMERIC_FIELDS = frozenset({"pieces", "rate", "amount", "quantity"})


def new_stack(
    text: str, log_id: int, actions: list[ParsedEvent], earlier: Draft | None = None,
    mode: str = "karigar",
) -> Stack:  # fmt: skip
    """`earlier`: the draft a typed answer continues. Chips she already tapped on it
    (contractor, order, batch, material) still hold after the sentence is read again."""
    drafts = [Draft(text=text, event=a, log_id=log_id, mode=mode) for a in actions]
    if drafts and earlier is not None:
        tapped = {f: getattr(earlier, f) for f in CHOICES if getattr(earlier, f) is not None}
        drafts[0] = drafts[0].model_copy(update=tapped)
    return Stack(text=text, log_id=log_id, drafts=drafts)


def resolve_stack(
    stack: Stack, ledgers: list[ContractorLedger], t: Strings, today: dt.date | None = None
) -> StackOutcome:
    """First open question (one at a time), a notice, or every action ready."""
    today = today or clock.today()
    current, steps, total = ledgers, [], len(stack.drafts)
    for i, draft in enumerate(stack.drafts):
        resolver = karkhana_compose.resolve if draft.mode == "karkhana" else compose.resolve
        outcome = resolver(draft, current, t, today)
        if isinstance(outcome, Ask):
            return StackAsk(outcome, i, total)
        if isinstance(outcome, Notice):
            prefix = f"{t['ask_step'].format(i=i + 1, n=total)} · " if total > 1 else ""
            return Notice(prefix + outcome.text, outcome.severity)
        assert isinstance(outcome, Ready)
        pending = outcome.pending.model_copy(update={"slot": i})
        steps.append(Step(pending, current))
        current = simulate(current, pending, today)
    return StackReady(steps, current)


def placeholder(slot: int) -> int:
    """Stand-in id for a contractor or batch that action `slot` would create."""
    return -(slot + 1)


def bases(p: PendingEvent) -> list[int]:
    """Earlier actions this one builds on (a contractor, batch, order or material they
    create)."""
    ids = (p.contractor_id, p.batch_id, p.order_id, p.material_id)
    return sorted({-i - 1 for i in ids if i is not None and i < 0})


def depends_on(p: PendingEvent) -> int | None:
    """The first earlier action this one builds on, for the note on its card."""
    found = bases(p)
    return found[0] if found else None


def broken_dependency(items: list[PendingEvent], kept: set[int]) -> tuple[int, int] | None:
    """(action, the action it needs) when she kept one but removed what it builds on."""
    for p in items:
        missing = [b for b in bases(p) if b not in kept]
        if p.slot in kept and missing:
            return p.slot, missing[0]
    return None


def _copy(ledger: ContractorLedger) -> ContractorLedger:
    return dataclasses.replace(
        ledger, batches=list(ledger.batches), returns=list(ledger.returns),
        rejections=list(ledger.rejections), payments=list(ledger.payments),
        orders=list(ledger.orders), costs=list(ledger.costs), materials=list(ledger.materials),
        handbacks=list(ledger.handbacks), shares=list(ledger.shares),
    )  # fmt: skip


def simulate(
    ledgers: list[ContractorLedger], p: PendingEvent, today: dt.date
) -> list[ContractorLedger]:
    """The ledgers as they would be after `p`, in memory only."""
    when, out = p.date or today, [_copy(x) for x in ledgers]
    target = next((x for x in out if x.id == p.contractor_id), None)
    if target is None:  # a new contractor, karigar or buyer named in this sentence
        new = Contractor(id=placeholder(p.slot), worker_id=0, name=p.new_contractor or "",
                         kind=p.new_kind)  # fmt: skip
        target = ContractorLedger(new)
        out.append(target)
    if p.kind == "material_received":
        target.batches.append(Batch(
            id=placeholder(p.slot), contractor_id=target.id, item=p.item or "",
            pieces_in=p.pieces, rate_per_piece=p.rate or ZERO, date=when, order_id=p.order_id,
        ))  # fmt: skip
    elif p.kind == "payment":
        target.payments.append(Payment(contractor_id=target.id, amount=p.amount or ZERO,
                                       deduction_amount=p.deduction, date=when,
                                       order_id=p.order_id))  # fmt: skip
    elif p.kind in {"order_created", "order_cost"}:
        _simulate_order(target, p, when)
    elif p.kind in {"material_issued", "material_back"}:
        _simulate_material(target, p, when)
    elif p.kind == "work_handed_back":
        assert p.batch_id is not None
        target.handbacks.append(HandBack(batch_id=p.batch_id, pieces=p.pieces, date=when))
    else:
        assert p.batch_id is not None
        if p.pieces:
            target.returns.append(
                ReturnEntry(batch_id=p.batch_id, pieces_returned=p.pieces, date=when)
            )
        if p.rejected_pieces:
            target.rejections.append(Rejection(
                batch_id=p.batch_id, pieces=p.rejected_pieces, date=when,
                material_returned=bool(p.material_returned),
            ))  # fmt: skip
    return out


def _simulate_order(buyer: ContractorLedger, p: PendingEvent, when: dt.date) -> None:
    if p.kind == "order_created":
        assert p.due is not None
        buyer.orders.append(CustomerOrder(
            id=placeholder(p.slot), worker_id=0, buyer_id=buyer.id, item=p.item or "",
            quantity=p.pieces, sell_rate=p.rate or ZERO, due_date=p.due, created_at=when,
        ))  # fmt: skip
    else:
        assert p.order_id is not None
        buyer.costs.append(OrderCost(order_id=p.order_id, description=p.description or "",
                                     amount=p.amount or ZERO, date=when))  # fmt: skip


def _simulate_material(karigar: ContractorLedger, p: PendingEvent, when: dt.date) -> None:
    assert p.batch_id is not None and p.quantity is not None
    if p.kind == "material_issued":
        karigar.materials.append(MaterialIssue(
            id=placeholder(p.slot), batch_id=p.batch_id, material=p.material or "",
            quantity=p.quantity, unit=p.unit, date=when,
        ))  # fmt: skip
        return
    for i, m in enumerate(karigar.materials):
        if m.id == p.material_id:  # a copy, so the real row is never touched
            back = m.returned_quantity + p.quantity
            karigar.materials[i] = m.model_copy(update={"returned_quantity": back})


def answer(stack: Stack, field: str, value: str) -> Stack:
    """A tapped chip answers the open question of the action being asked about."""
    drafts = list(stack.drafts)
    drafts[stack.asking] = compose.apply_answer(drafts[stack.asking], field, value)
    return stack.model_copy(update={"drafts": drafts})


def typed_answer(
    stack: Stack, text: str, ledgers: list[ContractorLedger], t: Strings, today: dt.date
) -> Stack | None:
    """A typed answer to a question about one of several actions. Read deterministically
    for the asked field; None when it does not fit (the same question is asked again)."""
    clean = " ".join(text.translate(DIGITS).split())
    value = _typed_value(stack.asking_field, clean, ledgers, t, today)
    if value is None:
        return None
    try:
        return answer(stack, stack.asking_field, value)
    except ValueError:
        return None


def _typed_value(
    field: str, text: str, ledgers: list[ContractorLedger], t: Strings, today: dt.date
) -> str | None:
    match field:
        case "pieces" | "rate" | "amount" | "quantity":
            return parse_spoken_number(text)
        case "item" | "material":
            return text or None
        case "contractor_id":
            hits = compose.fuzzy_contractors(text, ledgers)
            return str(hits[0].id) if len(hits) == 1 else None
        case "material_returned":
            said = text.casefold()
            return {t["yes"].casefold(): "true", t["no"].casefold(): "false"}.get(said)
        case "date":
            when = dates.resolve(text, today)
            return when.isoformat() if when else None
    return None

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

from app.i18n import Strings
from app.i18n.date_words import DIGITS
from app.ledger.engine import ZERO
from app.models import Batch, Contractor, Payment, Rejection, ReturnEntry
from app.schemas import ParsedEvent
from app.services import compose, dates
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


StackOutcome = StackAsk | StackReady | Notice


def new_stack(
    text: str, log_id: int, actions: list[ParsedEvent], contractor_id: int | None = None
) -> Stack:
    drafts = [Draft(text=text, event=a, log_id=log_id) for a in actions]
    if drafts and contractor_id is not None:  # a contractor chip tapped before re-asking
        drafts[0] = drafts[0].model_copy(update={"contractor_id": contractor_id})
    return Stack(text=text, log_id=log_id, drafts=drafts)


def resolve_stack(
    stack: Stack, ledgers: list[ContractorLedger], t: Strings, today: dt.date | None = None
) -> StackOutcome:
    """First open question (one at a time), a notice, or every action ready."""
    today = today or dt.date.today()
    current, steps, total = ledgers, [], len(stack.drafts)
    for i, draft in enumerate(stack.drafts):
        outcome = compose.resolve(draft, current, t, today)
        if isinstance(outcome, Ask):
            return StackAsk(outcome, i, total)
        if isinstance(outcome, Notice):
            prefix = f"{t['ask_step'].format(i=i + 1, n=total)} · " if total > 1 else ""
            return Notice(prefix + outcome.text, outcome.severity)
        assert isinstance(outcome, Ready)
        pending = outcome.pending.model_copy(update={"slot": i})
        steps.append(Step(pending, current))
        current = simulate(current, pending, today)
    return StackReady(steps)


def placeholder(slot: int) -> int:
    """Stand-in id for a contractor or batch that action `slot` would create."""
    return -(slot + 1)


def depends_on(p: PendingEvent) -> int | None:
    """The earlier action this one builds on (a contractor or batch it creates), if any."""
    ids = [i for i in (p.contractor_id, p.batch_id) if i is not None and i < 0]
    return -max(ids) - 1 if ids else None


def broken_dependency(items: list[PendingEvent], kept: set[int]) -> tuple[int, int] | None:
    """(action, the action it needs) when she kept one but removed what it builds on."""
    for p in items:
        base = depends_on(p)
        if p.slot in kept and base is not None and base not in kept:
            return p.slot, base
    return None


def _copy(ledger: ContractorLedger) -> ContractorLedger:
    return dataclasses.replace(
        ledger, batches=list(ledger.batches), returns=list(ledger.returns),
        rejections=list(ledger.rejections), payments=list(ledger.payments),
    )  # fmt: skip


def simulate(
    ledgers: list[ContractorLedger], p: PendingEvent, today: dt.date
) -> list[ContractorLedger]:
    """The ledgers as they would be after `p`, in memory only."""
    when, out = p.date or today, [_copy(x) for x in ledgers]
    target = next((x for x in out if x.id == p.contractor_id), None)
    if target is None:  # a new contractor named in this sentence
        name = p.new_contractor or ""
        target = ContractorLedger(Contractor(id=placeholder(p.slot), worker_id=0, name=name))
        out.append(target)
    if p.kind == "material_received":
        target.batches.append(Batch(
            id=placeholder(p.slot), contractor_id=target.id, item=p.item or "",
            pieces_in=p.pieces, rate_per_piece=p.rate or ZERO, date=when,
        ))  # fmt: skip
    elif p.kind == "payment":
        target.payments.append(Payment(contractor_id=target.id, amount=p.amount or ZERO,
                                       deduction_amount=p.deduction, date=when))  # fmt: skip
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
        case "pieces" | "rate" | "amount":
            found = NUMBER.search(text)
            return found.group(0) if found else None
        case "item":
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

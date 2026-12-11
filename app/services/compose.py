"""Turns a parsed sentence into ONE of: a question, an event ready to confirm, or a notice.

Every decision here is deterministic Python: which contractor (fuzzy match), which
batch (FIFO), whether a rate can be suggested, and what single question to ask when
something is missing. The LLM only supplied the raw fields in `ParsedEvent`.
"""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel
from rapidfuzz import fuzz, process, utils

from app import clock
from app.i18n import Strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.schemas import ParsedEvent
from app.services import dates, names
from app.services.ledger_view import ContractorLedger

MATCH_CUTOFF = 85  # rapidfuzz WRatio: "Ramesh bhai" ~95, "Mahesh" vs "Rameshbhai" ~60
TIE_MARGIN = 5  # two names this close to the best score -> ask which one


class Draft(BaseModel):
    """A sentence still being completed through ask-back answers."""

    text: str
    event: ParsedEvent
    log_id: int
    contractor_id: int | None = None  # set when she taps a contractor chip
    order_id: int | None = None  # karkhana: set when he taps an order chip
    batch_id: int | None = None  # karkhana: which batch material went out with
    material_id: int | None = None  # karkhana: which material came back
    mode: str = "karigar"  # whose book: "karigar" (hers) or "karkhana" (his)


class PendingEvent(BaseModel):
    """A fully resolved event, carried in the signed confirm token until she says yes."""

    kind: Literal[
        "material_received", "work_returned", "rejected", "payment", "order_created",
        "order_cost", "material_issued", "material_back", "work_handed_back",
    ]  # fmt: skip
    log_id: int
    contractor_id: int | None = None
    new_contractor: str | None = None
    batch_id: int | None = None
    item: str | None = None
    pieces: int = 0  # received, returned (work_returned) or handed back unworked
    said_total: int | None = None  # "111 diye, jisme se 19 reject": the 111 as she said it
    rejected_pieces: int = 0
    rate: Decimal | None = None
    rate_suggested: bool = False
    amount: Decimal | None = None
    deduction: Decimal = Decimal("0")
    deduction_reason: str | None = None
    material_returned: bool | None = None
    date: dt.date | None = None  # resolved from date_said; None means today
    slot: int = 0  # position in a multi-action sentence
    # Karkhana mode
    new_kind: str = "contractor"  # kind of a contractor row this event creates
    order_id: int | None = None  # batch, payment or cost linked to an order
    due: dt.date | None = None  # order_created: delivery day
    description: str | None = None  # order_cost
    material: str | None = None  # material_issued / material_back
    quantity: Decimal | None = None
    unit: str = ""
    material_id: int | None = None  # material_back: the issue it returns to


@dataclass(frozen=True)
class Chip:
    label: str
    value: str


@dataclass(frozen=True)
class Ask:
    field: str
    question: str
    chips: tuple[Chip, ...] = ()


@dataclass(frozen=True)
class Ready:
    pending: PendingEvent


@dataclass(frozen=True)
class Notice:
    text: str
    severity: str = "info"


Outcome = Ask | Ready | Notice
ANSWER_FIELDS = {
    "contractor_id", "pieces", "rate", "item", "material_returned", "amount", "date", "due",
    "order_id", "batch_id", "material_id", "quantity", "material",
}  # fmt: skip
ID_FIELDS = {"contractor_id", "order_id", "batch_id", "material_id"}


def to_money(value: float) -> Decimal:
    # Via str so 2.5 becomes exactly 2.50, never 2.4999...
    return le.money(Decimal(str(value)))


def snap_item(spoken: str, known: list[str]) -> str:
    """Use her existing spelling for an item if the spoken one is close enough."""
    if known:
        hit = process.extractOne(spoken, known, scorer=fuzz.WRatio, processor=utils.default_process)
        if hit and hit[1] >= MATCH_CUTOFF:
            return hit[0]
    clean = " ".join(spoken.split())
    return clean[:1].upper() + clean[1:]


def fuzzy_contractors(name: str, ledgers: list[ContractorLedger]) -> list[ContractorLedger]:
    """Best match, plus any others within TIE_MARGIN of it (a tie means: ask)."""
    # Each contractor is matched on every spelling it has (stored name and the names in
    # Gujarati / Devanagari), so "રમેશભાઈ" from Wispr Flow finds Rameshbhai.
    by_id = {x.id: x for x in ledgers}
    choices = {(x.id, n): n for x in ledgers for n in names.spellings(x.contractor)}
    scored = process.extract(
        name, choices, scorer=fuzz.WRatio, processor=utils.default_process,
        score_cutoff=MATCH_CUTOFF, limit=None,
    )  # fmt: skip
    best_by_id: dict[int, float] = {}
    for _, score, (cid, _) in scored:  # best score first
        best_by_id.setdefault(cid, score)
    if not best_by_id:
        return []
    best = max(best_by_id.values())
    return [by_id[cid] for cid, score in best_by_id.items() if best - score < TIE_MARGIN]


def _ask_contractor(pool: list[ContractorLedger], question: str, lang: str = "en") -> Ask:
    chips = tuple(Chip(names.contractor_name(x.contractor, lang), str(x.id)) for x in pool[:4])
    return Ask("contractor_id", question, chips)


def pick_contractor(
    draft: Draft,
    ledgers: list[ContractorLedger],
    pool: list[ContractorLedger],
    t: Strings,
    allow_new: bool,
) -> ContractorLedger | str | Ask:
    """Known contractor, a new contractor's name (str), or a question. Never a guess."""
    if draft.contractor_id is not None:
        chosen = [x for x in ledgers if x.id == draft.contractor_id]
        return chosen[0] if chosen else _ask_contractor(pool, t["ask_contractor"], t["_lang"])
    name = (draft.event.contractor_name or "").strip()
    if name:
        found = fuzzy_contractors(name, ledgers)
        if len(found) == 1:
            return found[0]
        if found:
            return _ask_contractor(found, t["ask_which_contractor"], t["_lang"])
        if allow_new:
            return " ".join(name.split())
        return _ask_contractor(pool, t["ask_contractor_unknown"].format(name=name), t["_lang"])
    if not allow_new and len(pool) == 1:
        return pool[0]  # only one contractor has open work: FIFO target, shown on the sheet
    return _ask_contractor(pool, t["ask_contractor"], t["_lang"])


def resolve(
    draft: Draft, ledgers: list[ContractorLedger], t: Strings, today: dt.date | None = None
) -> Outcome:
    match draft.event.event_type:
        case "material_received":
            outcome = _received(draft, ledgers, t)
        case "work_returned" | "rejected" | "work_handed_back":
            outcome = _work(draft, ledgers, t)
        case "payment":
            outcome = _payment(draft, ledgers, t)
        case _:
            return Notice(t["err_not_understood"])
    return finish_date(draft, outcome, t, today or clock.today())


def finish_date(draft: Draft, outcome: Outcome, t: Strings, today: dt.date) -> Outcome:
    """Last step for any ready event: the day it happened (today unless she said one)."""
    if not isinstance(outcome, Ready):
        return outcome
    when = dates.resolve(draft.event.date_said, today)
    if when is None:  # a day was said but is unclear: ask, never guess
        return Ask("date", t["ask_date"], date_chips(t, today))
    return Ready(outcome.pending.model_copy(update={"date": when}))


def date_chips(t: Strings, today: dt.date) -> tuple[Chip, ...]:
    days = (("date_today", 0), ("date_yesterday", 1), ("date_day_before", 2))
    return tuple(Chip(t[k], (today - dt.timedelta(days=n)).isoformat()) for k, n in days)


def _rate_chips(ledger: ContractorLedger | None) -> tuple[Chip, ...]:
    rates = [] if ledger is None else sorted({b.rate_per_piece for b in ledger.batches})
    return tuple(Chip(format_inr(r, always_paise=True), str(r)) for r in rates[:4])


def _received(draft: Draft, ledgers: list[ContractorLedger], t: Strings) -> Outcome:
    who = pick_contractor(draft, ledgers, ledgers, t, allow_new=True)
    if isinstance(who, Ask):
        return who
    ledger = who if isinstance(who, ContractorLedger) else None
    ev = draft.event
    if not ev.pieces or ev.pieces <= 0:
        return Ask("pieces", t["ask_pieces"])
    known = list(dict.fromkeys(b.item for b in (ledger.batches if ledger else [])))
    if not ev.item:
        return Ask("item", t["ask_item"], tuple(Chip(i, i) for i in known[:4]))
    item = snap_item(ev.item, known)
    suggested = ev.rate_per_piece is None or ev.rate_per_piece <= 0
    last = le.latest_rate(ledger.batch_inputs(), ledger.id, item) if ledger else None
    if suggested and last is None:
        return Ask("rate", t["ask_rate"], _rate_chips(ledger))
    rate = last if suggested else to_money(ev.rate_per_piece or 0)
    return Ready(PendingEvent(
        kind="material_received", log_id=draft.log_id, item=item, pieces=ev.pieces, rate=rate,
        rate_suggested=suggested, contractor_id=ledger.id if ledger else None,
        new_contractor=None if ledger else str(who),
    ))  # fmt: skip


def _work(draft: Draft, ledgers: list[ContractorLedger], t: Strings) -> Outcome:
    open_pool = [x for x in ledgers if le.match_batch_fifo(x.batch_inputs())]
    if not open_pool:
        return Notice(t["err_nothing_open"])
    who = pick_contractor(draft, ledgers, open_pool, t, allow_new=False)
    if isinstance(who, Ask):
        return who
    assert isinstance(who, ContractorLedger)
    ev = draft.event
    open_items = [b.item for b in who.batches]
    item = snap_item(ev.item, open_items) if ev.item else None
    batch = le.match_batch_fifo(who.batch_inputs(), item)
    if batch is None:
        return Notice(t["err_no_open_batch"].format(contractor=who.contractor.name))
    pending = le.pending(batch)
    if not ev.pieces or ev.pieces <= 0:
        return Ask("pieces", t[ASK_PIECES[ev.event_type]], (Chip(str(pending), str(pending)),))
    split = _work_counts(ev)
    if split is None:  # "100 diye, jisme se 120 reject": cannot be; never guess which
        return Notice(t["err_part_bigger"].format(total=ev.pieces, part=ev.rejected_pieces),
                      "warning")  # fmt: skip
    returned, rejected = split
    fitting = le.match_batch_fifo(who.batch_inputs(), item, pieces=returned + rejected)
    if fitting is None:
        return Notice(t["err_too_many"].format(n=pending, item=batch.item), "warning")
    batch = fitting
    if rejected and ev.material_returned is None:
        return Ask("material_returned", t["ask_material"],
                   (Chip(t["yes"], "true"), Chip(t["no"], "false")))  # fmt: skip
    return Ready(PendingEvent(
        kind=ev.event_type, log_id=draft.log_id, contractor_id=who.id, batch_id=batch.id,
        item=batch.item, pieces=returned, rejected_pieces=rejected,
        material_returned=ev.material_returned if rejected else None,
        said_total=ev.pieces if ev.rejected_included and rejected else None,
    ))  # fmt: skip


ASK_PIECES = {
    "rejected": "ask_pieces_rejected",
    "work_returned": "ask_pieces_returned",
    "work_handed_back": "ask_pieces_handed_back",
}


def _work_counts(ev: ParsedEvent) -> tuple[int, int] | None:
    """(pieces that came back as done work or unworked, pieces rejected). When the
    rejected pieces are part of the total she said, Python takes them out of it; None
    when that part is bigger than the whole."""
    pieces = ev.pieces or 0
    if ev.event_type == "rejected":
        return 0, pieces
    if ev.event_type == "work_handed_back":
        return pieces, 0
    rejected = max(ev.rejected_pieces or 0, 0)
    if not ev.rejected_included or not rejected:
        return pieces, rejected
    try:
        return le.accepted_out_of(pieces, rejected), rejected
    except le.LedgerError:
        return None


def _payment(draft: Draft, ledgers: list[ContractorLedger], t: Strings) -> Outcome:
    who = pick_contractor(draft, ledgers, ledgers, t, allow_new=True)
    if isinstance(who, Ask):
        return who
    ledger = who if isinstance(who, ContractorLedger) else None
    ev = draft.event
    if not ev.amount or ev.amount <= 0:
        due = le.summarize(ledger.batch_inputs(), ledger.payment_inputs()).due if ledger else 0
        chips = (Chip(format_inr(due), str(due)),) if due > 0 else ()
        return Ask("amount", t["ask_amount"], chips)
    deduction = to_money(ev.deduction_amount) if (ev.deduction_amount or 0) > 0 else Decimal("0")
    return Ready(PendingEvent(
        kind="payment", log_id=draft.log_id, amount=to_money(ev.amount), deduction=deduction,
        deduction_reason=ev.deduction_reason if deduction else None,
        contractor_id=ledger.id if ledger else None, new_contractor=None if ledger else str(who),
    ))  # fmt: skip


def apply_answer(draft: Draft, field: str, value: str) -> Draft:
    """A tapped chip fills exactly the field that was asked. Raises ValueError if invalid."""
    if field not in ANSWER_FIELDS:
        raise ValueError(field)
    if field in ID_FIELDS:
        return draft.model_copy(update={field: int(value)})
    update: dict[str, object]
    try:
        match field:
            case "pieces":
                update = {"pieces": _positive_int(value)}
            case "rate" | "amount" | "quantity":
                number = Decimal(value)
                if number <= 0:
                    raise ValueError(value)
                key = {"rate": "rate_per_piece"}.get(field, field)
                update = {key: float(number)}
            case "item" | "material":
                update = {field: value.strip()[:60] or None}
            case "date":
                update = {"date_said": dt.date.fromisoformat(value).isoformat()}
            case "due":
                update = {"due_said": dt.date.fromisoformat(value).isoformat()}
            case _:
                update = {"material_returned": value == "true"}
    except InvalidOperation as exc:
        raise ValueError(value) from exc
    return draft.model_copy(update={"event": draft.event.model_copy(update=update)})


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise ValueError(value)
    return number

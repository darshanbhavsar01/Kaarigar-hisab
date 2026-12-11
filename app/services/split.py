"""Her informal split of one batch with fellow workers: said -> checked -> confirmed -> saved.

Kept apart from the main composer on purpose: sharing work is an arrangement between
women, not an entry in the contractor's book, so it never changes what he owes her.
Every decision is Python: names snap to helpers she used before, a name said twice is
one helper, and the total may never exceed what she received (app/ledger/shares.py).
Any problem comes back as one sentence that is shown and spoken.
"""

import datetime as dt
from dataclasses import dataclass

from pydantic import BaseModel
from rapidfuzz import fuzz, process, utils
from sqlmodel import Session

from app.i18n import Strings, format_date, speech_strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.ledger import shares as ls
from app.models import VoiceLog, WorkShare, name_key
from app.schemas import BatchPage, ParsedSplit, ShareRow, SplitRow
from app.services.events import AlreadySaved
from app.services.ledger_view import ContractorLedger, load_ledgers

MATCH_CUTOFF = 85  # same fuzzy bar as contractor names


class SplitPlan(BaseModel):
    """A checked split, carried in the signed token until she says yes."""

    batch_id: int
    log_id: int
    shares: list[tuple[str, int]]


@dataclass(frozen=True)
class SplitProblem:
    text: str
    speech: str


@dataclass(frozen=True)
class SplitReview:
    plan: SplitPlan
    rows: list[SplitRow]
    total: int
    left: int
    speech: str


@dataclass(frozen=True)
class Found:
    ledger: ContractorLedger
    batch: le.BatchIn


def find_batch(ledgers: list[ContractorLedger], batch_id: int) -> Found | None:
    for x in ledgers:
        for b in x.batch_inputs():
            if b.id == batch_id:
                return Found(x, b)
    return None


def helper_names(ledgers: list[ContractorLedger]) -> list[str]:
    """Every helper she has shared work with, first spelling kept."""
    names: dict[str, str] = {}
    for x in ledgers:
        for s in x.shares:
            names.setdefault(name_key(s.helper), s.helper)
    return list(names.values())


def _snap(name: str, known: list[str]) -> str:
    clean = " ".join(name.split())
    if known:
        hit = process.extractOne(clean, known, scorer=fuzz.WRatio, processor=utils.default_process)
        if hit and hit[1] >= MATCH_CUTOFF:
            return hit[0]
    return clean[:1].upper() + clean[1:]


def problem(key: str, t: Strings, **values: object) -> SplitProblem:
    return SplitProblem(t[key].format(**values), speech_strings(t)[key].format(**values))


def _merged(parsed: ParsedSplit, known: list[str]) -> list[tuple[str, int]]:
    """Helpers in the order said; "Asha ko 50 ... Asha ko 20" is one helper with 70."""
    totals: dict[str, tuple[str, int]] = {}
    for s in parsed.shares:
        name = _snap(s.helper or "", known)
        first, count = totals.get(name_key(name), (name, 0))
        totals[name_key(name)] = (first, count + (s.pieces or 0))
    return list(totals.values())


def review(
    parsed: ParsedSplit, found: Found, log_id: int, known: list[str], t: Strings
) -> SplitReview | SplitProblem:
    """The checked split ready to confirm, or the one problem to say back to her."""
    if not parsed.shares:
        return problem("split_err_empty", t)
    if any(not (s.helper or "").strip() for s in parsed.shares):
        return problem("split_err_name", t)
    missing = next((s for s in parsed.shares if not s.pieces or s.pieces <= 0), None)
    if missing is not None:
        return problem("split_err_pieces", t, name=_snap(missing.helper or "", known))
    plan = _merged(parsed, known)
    check = ls.check_split(found.batch, _earlier(found), [n for _, n in plan])
    if not check.ok:
        key = "split_err_over_again" if check.already else "split_err_over"
        return problem(key, t, limit=check.limit, already=check.already, asked=check.asked,
                        over=check.over)  # fmt: skip
    rows = [SplitRow(name, n, ls.helper_amount(n, found.batch.rate)) for name, n in plan]
    return SplitReview(SplitPlan(batch_id=found.batch.id, log_id=log_id, shares=plan), rows,
                       check.asked, check.left, _speech(rows, check.left, t))  # fmt: skip


def _earlier(found: Found) -> list[int]:
    return [s.pieces for s in found.ledger.shares if s.batch_id == found.batch.id]


def _speech(rows: list[SplitRow], left: int, t: Strings) -> str:
    ts = speech_strings(t)
    parts = [ts["split_say_row"].format(name=r.helper, pieces=r.pieces) for r in rows]
    parts += [ts["split_say_left"].format(n=left), ts["say_is_correct"]]
    return " ".join(parts)


def save(session: Session, worker_id: int, plan: SplitPlan, today: dt.date) -> int:
    """Write the split after re-checking it against the book as it is now. Returns the
    batch id. Raises AlreadySaved on a double tap and LedgerError if it no longer fits."""
    log = session.get(VoiceLog, plan.log_id)
    if log is None or log.worker_id != worker_id:
        raise le.LedgerError("unknown voice log")
    if log.confirmed:
        raise AlreadySaved
    found = find_batch(load_ledgers(session, worker_id), plan.batch_id)
    if found is None or found.ledger.kind != "contractor":
        raise le.LedgerError("batch not found")
    if not ls.check_split(found.batch, _earlier(found), [n for _, n in plan.shares]).ok:
        raise le.LedgerError("split is more than the batch")
    for helper, pieces in plan.shares:
        session.add(WorkShare(batch_id=found.batch.id, helper=helper, pieces=pieces, date=today,
                              voice_log_id=log.id))  # fmt: skip
    log.confirmed = True
    session.add(log)
    session.commit()
    return found.batch.id


def mark_paid(session: Session, worker_id: int, share_id: int, today: dt.date) -> int:
    """She handed this helper her money. Returns the batch id; LedgerError if not hers."""
    for x in load_ledgers(session, worker_id):
        for s in x.shares:
            if s.id == share_id:
                s.paid_on = s.paid_on or today
                session.add(s)
                session.commit()
                return s.batch_id
    raise le.LedgerError("share not found")


def batch_page(found: Found, t: Strings) -> BatchPage:
    """One batch: her numbers with the contractor, and who she shared it with."""
    b, x = found.batch, found.ledger
    mine = [s for s in x.shares if s.batch_id == b.id]
    rows = [
        ShareRow(s.id or 0, s.helper, s.pieces, ls.helper_amount(s.pieces, b.rate), s.date,
                 s.paid_on)
        for s in mine
    ]  # fmt: skip
    shared = sum(s.pieces for s in mine)
    owed = le.money(sum((r.amount for r in rows if r.paid_on is None), le.ZERO))
    ts = speech_strings(t)
    speech = ts["batch_say"].format(
        item=b.item, contractor=x.contractor.name, pieces=b.pieces_in, pending=le.pending(b),
        earned=format_inr(le.earned(b)),
    )  # fmt: skip
    return BatchPage(
        batch_id=b.id, contractor_id=x.id, contractor=x.contractor.name, item=b.item,
        date_label=format_date(b.on, t["_lang"]), rate=b.rate, pieces_in=b.pieces_in,
        returned=le.returned(b), rejected=le.rejected(b), handed_back=le.handed_back(b),
        pending=le.pending(b), earned=le.earned(b), shares=rows, shared=shared,
        can_share=max(ls.shareable(b) - shared, 0), helpers_owed=owed,
        splittable=x.kind == "contractor", speech=speech,
    )  # fmt: skip

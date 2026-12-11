"""Her side of the trust loop: replies on Home, claim chips, per-batch badges, and the
contractor-acknowledged total for the Pramaan PDF. Numbers come from app/ledger."""

import datetime as dt
import json
from dataclasses import dataclass, field
from decimal import Decimal

from sqlmodel import Session

from app import clock
from app.i18n import Strings
from app.i18n.numbers import format_inr
from app.ledger import engine as le
from app.ledger.verify import Agreed, batch_verification, verified_total
from app.models import Contractor, ShareLink
from app.services import sharing
from app.services.ledger_view import ContractorLedger, load_ledgers
from app.services.snapshot import agreed_fingerprints

MAX_REPLIES = 3


@dataclass(frozen=True)
class ReplyView:
    contractor_id: int
    text: str
    date: dt.date
    agreed: bool


@dataclass(frozen=True)
class ClaimView:
    id: int
    text: str


@dataclass(frozen=True)
class HomeTrust:
    replies: list[ReplyView] = field(default_factory=list)
    toast: str | None = None
    claims: list[ClaimView] = field(default_factory=list)
    unseen: list[ShareLink] = field(default_factory=list)


@dataclass(frozen=True)
class ContractorTrust:
    badges: dict[int, str] = field(default_factory=dict)
    reply: ReplyView | None = None


@dataclass(frozen=True)
class Acknowledgement:
    contractor: str
    acknowledged: Decimal
    earned: Decimal
    agreed_on: dt.date


def agreed_snapshots(links: list[ShareLink], contractor_id: int) -> list[Agreed]:
    return [
        agreed_fingerprints(json.loads(x.snapshot_json))
        for x in links
        if x.contractor_id == contractor_id and x.response == "agreed" and x.kind == "statement"
    ]


def reply_text(link: ShareLink, name: str, t: Strings) -> str:
    if link.response == "agreed":
        return t["reply_agreed"].format(contractor=name)
    reasons = [t[f"p_reason_{r}"] for r in json.loads(link.reasons_json or "[]")]
    if link.note:
        reasons.append(f'"{link.note}"')
    return t["reply_disputed"].format(contractor=name, reasons=", ".join(reasons) or "-")


def _reply(link: ShareLink, name: str, t: Strings) -> ReplyView:
    assert link.responded_at is not None
    day = clock.local_date(sharing.aware(link.responded_at))
    return ReplyView(link.contractor_id, reply_text(link, name, t), day, link.response == "agreed")


def _answered(links: list[ShareLink]) -> list[ShareLink]:
    done = [x for x in links if x.response is not None and x.responded_at is not None]
    return sorted(done, key=lambda x: sharing.aware(x.responded_at or x.created_at), reverse=True)


def home_trust(session: Session, worker_id: int, t: Strings) -> HomeTrust:
    links = sharing.worker_links(session, worker_id)
    names = {x.contractor_id: _name(session, x.contractor_id) for x in links}
    answered = _answered(links)
    replies = [_reply(x, names[x.contractor_id], t) for x in answered[:MAX_REPLIES]]
    unseen = [x for x in answered if x.response_seen_at is None]
    toast = reply_text(unseen[0], names[unseen[0].contractor_id], t) if unseen else None
    claims = [
        ClaimView(claim.id or 0, t["claim_text"].format(
            contractor=names.get(link.contractor_id, ""), amount=format_inr(claim.amount),
            utr=t["claim_utr"].format(utr=claim.utr) if claim.utr else "",
        ))
        for claim, link in sharing.worker_claims(session, worker_id)
    ]  # fmt: skip
    return HomeTrust(replies, toast, claims, unseen)


def _name(session: Session, contractor_id: int) -> str:
    contractor = session.get(Contractor, contractor_id)
    return contractor.name if contractor else ""


def order_reply(
    session: Session, worker_id: int, order_id: int, buyer: str, t: Strings
) -> ReplyView | None:
    """The buyer's latest answer to a bill for this order."""
    links = [x for x in sharing.worker_links(session, worker_id)
             if sharing.bill_order_id(x) == order_id]  # fmt: skip
    answered = _answered(links)
    return _reply(answered[0], buyer, t) if answered else None


def contractor_trust(
    session: Session, worker_id: int, ledger: ContractorLedger, t: Strings
) -> ContractorTrust:
    links = [x for x in sharing.worker_links(session, worker_id) if x.contractor_id == ledger.id]
    status = batch_verification(ledger.batch_inputs(), agreed_snapshots(links, ledger.id))
    badges = {bid: s.value for bid, s in status.items() if s.value != "not_shared"}
    answered = _answered(links)
    reply = _reply(answered[0], ledger.contractor.name, t) if answered else None
    return ContractorTrust(badges, reply)


def acknowledgements(session: Session, worker_id: int) -> list[Acknowledgement]:
    """Per contractor with an agreed link: earnings on still-unchanged agreed batches."""
    links = sharing.worker_links(session, worker_id)
    result = []
    for ledger in load_ledgers(session, worker_id):
        agreed = [
            x for x in links
            if x.contractor_id == ledger.id and x.response == "agreed" and x.kind == "statement"
        ]  # fmt: skip
        if not agreed:
            continue
        batches = ledger.batch_inputs()
        snaps = agreed_snapshots(agreed, ledger.id)
        earned = le.money(sum((le.earned(b) for b in batches), Decimal(0)))
        last = clock.local_date(max(sharing.aware(x.responded_at or x.created_at) for x in agreed))
        result.append(Acknowledgement(ledger.contractor.name,
                                      verified_total(batches, snaps), earned, last))  # fmt: skip
    return result

"""Digital Parchi links: created only when she taps Share; read, answered and paid
through by the other side without a login.

A response is recorded once; "I paid" only opens a claim. Money reaches the ledger
only through her normal confirm sheet.
"""

import datetime as dt
import json
import secrets
from decimal import Decimal

from sqlmodel import Session, col, select

from app import clock
from app.ledger import engine as le
from app.models import PaymentClaim, ShareLink, VoiceLog, Worker, utcnow
from app.services.compose import PendingEvent
from app.services.karkhana_view import OrderSummary, all_orders_any
from app.services.ledger_view import ContractorLedger, load_ledgers
from app.services.snapshot import build_snapshot, canonical_json, snapshot_hash

LINK_DAYS = 30
REASONS = ("pieces", "rate", "payment", "reject")
MAX_NOTE = 200
MAX_UTR = 30


def aware(moment: dt.datetime) -> dt.datetime:
    """SQLite hands datetimes back without a timezone; they were stored as UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)


def create_link(
    session: Session, worker: Worker, ledger: ContractorLedger, lang: str, now: dt.datetime
) -> ShareLink:
    assert worker.id is not None
    snapshot = build_snapshot(ledger, worker.name)
    link = ShareLink(
        public_id=secrets.token_urlsafe(16), worker_id=worker.id, contractor_id=ledger.id,
        lang=lang, snapshot_json=canonical_json(snapshot), snapshot_hash=snapshot_hash(snapshot),
        created_at=now, expires_at=now + dt.timedelta(days=LINK_DAYS),
    )  # fmt: skip
    session.add(link)
    session.commit()
    return link


def bill_snapshot(worker: Worker, order: OrderSummary) -> dict:
    """The bill's numbers as sent, frozen the same way as a statement."""
    return {
        "kind": "bill", "order_id": order.id, "seller": worker.business_name or worker.name,
        "buyer": order.buyer, "item": order.item, "quantity": order.quantity,
        "rate": str(le.money(order.sell_rate)), "total": str(order.margin.revenue),
        "received": str(order.received), "balance": str(order.balance),
        "due": order.due.isoformat(),
    }  # fmt: skip


def create_bill_link(
    session: Session, worker: Worker, order: OrderSummary, lang: str, now: dt.datetime
) -> ShareLink:
    """A bill for one order, sent to the buyer; only when he taps Send."""
    assert worker.id is not None
    snapshot = bill_snapshot(worker, order)
    link = ShareLink(
        public_id=secrets.token_urlsafe(16), worker_id=worker.id, contractor_id=order.buyer_id,
        kind="bill", lang=lang, snapshot_json=canonical_json(snapshot),
        snapshot_hash=snapshot_hash(snapshot), created_at=now,
        expires_at=now + dt.timedelta(days=LINK_DAYS),
    )  # fmt: skip
    session.add(link)
    session.commit()
    return link


def bill_order_id(link: ShareLink) -> int | None:
    return json.loads(link.snapshot_json).get("order_id") if link.kind == "bill" else None


def get_live(session: Session, public_id: str, now: dt.datetime) -> ShareLink | None:
    """The link, unless it is unknown, expired or revoked."""
    link = session.exec(select(ShareLink).where(ShareLink.public_id == public_id)).first()
    if link is None or link.revoked_at is not None or aware(link.expires_at) <= now:
        return None
    return link


def record_view(session: Session, link: ShareLink, now: dt.datetime) -> None:
    if link.first_viewed_at is None:
        link.first_viewed_at = now
        session.add(link)
        session.commit()


def respond(
    session: Session, link: ShareLink, agreed: bool, reasons: list[str], note: str,
    now: dt.datetime,
) -> bool:  # fmt: skip
    """Record agree / dispute once. False if already answered (she can send a new link)."""
    if link.response is not None:
        return False
    link.response = "agreed" if agreed else "disputed"
    if not agreed:
        link.reasons_json = json.dumps([r for r in REASONS if r in reasons])
        link.note = " ".join(note.split())[:MAX_NOTE] or None
    link.responded_at = now
    session.add(link)
    session.commit()
    return True


def _ledger(session: Session, link: ShareLink) -> ContractorLedger | None:
    ledgers = load_ledgers(session, link.worker_id)
    return next((x for x in ledgers if x.id == link.contractor_id), None)


def current_due(session: Session, link: ShareLink) -> Decimal:
    """Live due from the ledger, so a UPI request never asks for money already paid.
    For a bill, the live balance of that one order."""
    order_id = bill_order_id(link)
    if order_id is not None:
        ledgers = load_ledgers(session, link.worker_id)
        summary = next((o for o in all_orders_any(ledgers, clock.today()) if o.id == order_id),
                       None)  # fmt: skip
        return summary.balance if summary else Decimal(0)
    ledger = _ledger(session, link)
    if ledger is None:
        return Decimal(0)
    return le.summarize(ledger.batch_inputs(), ledger.payment_inputs()).due


def open_claim(session: Session, link: ShareLink) -> PaymentClaim | None:
    return session.exec(
        select(PaymentClaim).where(
            PaymentClaim.share_link_id == link.id, PaymentClaim.status == "open"
        )
    ).first()


def claim_payment(
    session: Session, link: ShareLink, utr: str, now: dt.datetime
) -> PaymentClaim | None:
    """ "Maine bhej diya": a claim for the live due. None if nothing is due or a claim is
    already waiting for her."""
    due = current_due(session, link)
    if due <= 0 or open_claim(session, link) is not None:
        return None
    assert link.id is not None
    clean = "".join(ch for ch in utr if ch.isalnum())[:MAX_UTR] or None
    claim = PaymentClaim(share_link_id=link.id, amount=due, utr=clean, created_at=now)
    session.add(claim)
    session.commit()
    return claim


def worker_links(session: Session, worker_id: int) -> list[ShareLink]:
    return list(
        session.exec(
            select(ShareLink)
            .where(ShareLink.worker_id == worker_id)
            .order_by(col(ShareLink.created_at))
        ).all()
    )


def worker_claims(session: Session, worker_id: int) -> list[tuple[PaymentClaim, ShareLink]]:
    rows = session.exec(
        select(PaymentClaim, ShareLink)
        .where(PaymentClaim.share_link_id == ShareLink.id)
        .where(ShareLink.worker_id == worker_id, PaymentClaim.status == "open")
        .order_by(col(PaymentClaim.created_at))
    ).all()
    return [(claim, link) for claim, link in rows]


def _her_claim(session: Session, worker_id: int, claim_id: int) -> PaymentClaim | None:
    for claim, _ in worker_claims(session, worker_id):
        if claim.id == claim_id:
            return claim
    return None


def claim_pending(session: Session, worker_id: int, claim_id: int) -> PendingEvent | None:
    """Opens the normal payment confirm sheet for a claim; nothing is saved yet. The
    VoiceLog keeps the audit trail, like a spoken payment."""
    claim = _her_claim(session, worker_id, claim_id)
    link = session.get(ShareLink, claim.share_link_id) if claim else None
    if claim is None or link is None:
        return None
    log = VoiceLog(worker_id=worker_id, event_type="payment",
                   raw_text=f"[UPI claim] {claim.amount} UTR {claim.utr or '-'}")  # fmt: skip
    session.add(log)
    session.commit()
    claim.voice_log_id = log.id
    session.add(claim)
    session.commit()
    assert log.id is not None
    # A bill's payment is money in from the buyer, against that order.
    return PendingEvent(
        kind="payment", log_id=log.id, contractor_id=link.contractor_id, amount=claim.amount,
        order_id=bill_order_id(link), new_kind="buyer" if link.kind == "bill" else "contractor",
    )  # fmt: skip


def settle_claim_for_log(session: Session, log_id: int) -> None:
    """Her confirm on a claim's sheet marks the claim confirmed."""
    claim = session.exec(select(PaymentClaim).where(PaymentClaim.voice_log_id == log_id)).first()
    if claim is not None and claim.status == "open":
        claim.status = "confirmed"
        session.add(claim)
        session.commit()


def dismiss_claim(session: Session, worker_id: int, claim_id: int) -> bool:
    claim = _her_claim(session, worker_id, claim_id)
    if claim is None:
        return False
    claim.status = "dismissed"
    session.add(claim)
    session.commit()
    return True


def mark_replies_seen(session: Session, links: list[ShareLink]) -> None:
    now = utcnow()
    for link in links:
        link.response_seen_at = now
        session.add(link)
    session.commit()

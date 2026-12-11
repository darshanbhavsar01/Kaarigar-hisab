"""The contractor portal: every hisaab a karigar chose to send to this phone number.

Only what was sent (the frozen ShareLink snapshot) is shown, never a live ledger, so
logging in shows a contractor nothing he could not already open from WhatsApp."""

import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal

from sqlmodel import Session, col, select

from app import clock
from app.models import Contractor, ShareLink, Worker


@dataclass(frozen=True)
class PortalRow:
    public_id: str
    sender: str  # her name, or the karkhana's business name on a bill
    kind: str  # statement | bill
    sent_on: dt.date
    amount: Decimal  # what the snapshot says is due (never negative)
    response: str | None  # agreed | disputed | None
    lang: str
    live: bool  # still opens; old or withdrawn links are listed but not linked


def _amount(link: ShareLink) -> Decimal:
    snapshot = json.loads(link.snapshot_json)
    raw = snapshot["balance"] if link.kind == "bill" else snapshot["totals"]["due"]
    return max(Decimal(raw), Decimal(0))


def _sender(link: ShareLink, worker: Worker) -> str:
    if link.kind == "bill":
        return json.loads(link.snapshot_json).get("seller") or worker.business_name or worker.name
    return worker.name


def portal_rows(session: Session, phone: str, now: dt.datetime) -> list[PortalRow]:
    query = (
        select(ShareLink, Worker)
        .join(Contractor, col(ShareLink.contractor_id) == Contractor.id)
        .join(Worker, col(ShareLink.worker_id) == Worker.id)
        .where(Contractor.phone == phone)
        .order_by(col(ShareLink.created_at).desc(), col(ShareLink.id).desc())
    )
    return [
        PortalRow(
            public_id=link.public_id, sender=_sender(link, worker), kind=link.kind,
            sent_on=clock.local_date(link.created_at), amount=_amount(link), response=link.response,
            lang=link.lang, live=link.revoked_at is None and now < link.expires_at,
        )
        for link, worker in session.exec(query).all()
    ]  # fmt: skip

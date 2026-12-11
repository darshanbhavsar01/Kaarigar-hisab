"""View model for the public Digital Parchi page (/p/{id}) the contractor opens."""

import datetime as dt
import json
from dataclasses import dataclass
from decimal import Decimal

from sqlmodel import Session

from app import clock
from app.i18n import Strings, speech_strings
from app.models import ShareLink, Worker
from app.services import sharing, speech, upi
from app.services.snapshot import SnapView, snapshot_view


@dataclass(frozen=True)
class PublicParchi:
    snap: SnapView
    due: Decimal  # never below zero; an advance shows as nothing due
    sent_on: dt.date
    response: str | None
    responded_on: dt.date | None
    due_now: Decimal
    upi_uri: str | None
    qr_svg: str | None
    claim_open: bool
    speech: str


def _upi(worker: Worker | None, link: ShareLink, due: Decimal, contractor: str) -> str | None:
    if worker is None or not worker.upi_id or due <= 0 or not upi.valid_vpa(worker.upi_id):
        return None
    note = f"Kaarigar Hisaab {contractor}"
    return upi.upi_uri(worker.upi_id, worker.name, due, note, link.public_id)


def public_parchi(session: Session, link: ShareLink, t: Strings) -> PublicParchi:
    snap = snapshot_view(json.loads(link.snapshot_json))
    due_now = sharing.current_due(session, link)
    uri = _upi(session.get(Worker, link.worker_id), link, due_now, snap.contractor)
    due = max(snap.due, Decimal(0))
    ts = speech_strings(t)
    said = ts["say_parchi"].format(
        worker=snap.worker, contractor=snap.contractor, earned=speech.money(snap.earned, ts),
        paid=speech.money(snap.paid, ts), due=speech.money(due, ts),
    )  # fmt: skip
    responded = clock.local_date(link.responded_at) if link.responded_at else None
    return PublicParchi(
        snap=snap, due=due, sent_on=clock.local_date(link.created_at), response=link.response,
        responded_on=responded, due_now=due_now, upi_uri=uri,
        qr_svg=upi.qr_svg(uri) if uri else None,
        claim_open=sharing.open_claim(session, link) is not None, speech=said,
    )  # fmt: skip


@dataclass(frozen=True)
class PublicBill:
    """A bill link as the buyer sees it: the frozen bill, plus the live balance to pay."""

    seller: str
    buyer: str
    item: str
    quantity: int
    rate: Decimal
    total: Decimal
    received: Decimal
    balance: Decimal
    due: dt.date
    sent_on: dt.date
    response: str | None
    responded_on: dt.date | None
    due_now: Decimal
    upi_uri: str | None
    qr_svg: str | None
    claim_open: bool
    speech: str


def public_bill(session: Session, link: ShareLink, t: Strings) -> PublicBill:
    snap = json.loads(link.snapshot_json)
    due_now = sharing.current_due(session, link)
    worker = session.get(Worker, link.worker_id)
    uri = None
    if worker and worker.upi_id and due_now > 0 and upi.valid_vpa(worker.upi_id):
        note, ref = f"Order {snap['order_id']} {snap['item']}", f"KHO{snap['order_id']}"
        uri = upi.upi_uri(worker.upi_id, snap["seller"], due_now, note, ref)
    balance = max(Decimal(snap["balance"]), Decimal(0))
    ts = speech_strings(t)
    said = ts["say_bill"].format(
        seller=snap["seller"],
        item=snap["item"],
        quantity=snap["quantity"],
        balance=speech.money(balance, ts),
    )
    responded = clock.local_date(link.responded_at) if link.responded_at else None
    return PublicBill(
        seller=snap["seller"], buyer=snap["buyer"], item=snap["item"], quantity=snap["quantity"],
        rate=Decimal(snap["rate"]), total=Decimal(snap["total"]),
        received=Decimal(snap["received"]), balance=balance,
        due=dt.date.fromisoformat(snap["due"]), sent_on=clock.local_date(link.created_at),
        response=link.response, responded_on=responded, due_now=due_now, upi_uri=uri,
        qr_svg=upi.qr_svg(uri) if uri else None,
        claim_open=sharing.open_claim(session, link) is not None, speech=said,
    )  # fmt: skip

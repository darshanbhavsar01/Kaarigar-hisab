"""Demo ledger for "Sunita ben" (docs/PRODUCT.md section 7).

Dates are relative to today so the demo looks fresh on any judging day: Rameshbhai's
work falls on exactly 5 working days in the last 10 days (₹1,340 / 5 = ₹268/day), and
Sethji's clean agarbatti batch is over a month old so it stays out of that figure.
"""

import datetime as dt
from decimal import Decimal as D

from sqlmodel import Session, col, delete, select

from app.models import (
    Batch,
    Contractor,
    Payment,
    Rejection,
    ReturnEntry,
    VoiceLog,
    WorkDay,
    Worker,
)

DEMO_NAME = "Sunita ben"


def seed_demo(session: Session, today: dt.date | None = None) -> Worker:
    """Create the demo worker and ledger once; return the existing one if present."""
    existing = session.exec(select(Worker).where(Worker.is_demo)).first()
    if existing:
        return existing
    today = today or dt.date.today()
    # Hinglish so judges can read it; Settings switches to Gujarati in one tap.
    worker = Worker(name=DEMO_NAME, language="hinglish", is_demo=True)
    session.add(worker)
    session.flush()
    assert worker.id is not None
    _seed_rameshbhai(session, worker.id, today)
    _seed_sethji(session, worker.id, today)
    session.commit()
    return worker


def _days_ago(today: dt.date, n: int) -> dt.date:
    return today - dt.timedelta(days=n)


def _add(session: Session, *rows: object) -> None:
    for row in rows:
        session.add(row)
    session.flush()


def _seed_rameshbhai(session: Session, worker_id: int, today: dt.date) -> None:
    a, b, c, d, e = (_days_ago(today, n) for n in (8, 6, 4, 2, 1))
    ramesh = Contractor(worker_id=worker_id, name="Rameshbhai")
    _add(session, ramesh)
    assert ramesh.id is not None
    aari1 = Batch(
        contractor_id=ramesh.id,
        item="Aari embroidery",
        pieces_in=200,
        rate_per_piece=D("3.00"),
        date=a,
    )
    zari = Batch(
        contractor_id=ramesh.id, item="Zari border", pieces_in=150, rate_per_piece=D("4.00"), date=c
    )
    aari2 = Batch(
        contractor_id=ramesh.id,
        item="Aari embroidery",
        pieces_in=100,
        rate_per_piece=D("2.50"),
        date=d,
    )
    _add(session, aari1, zari, aari2)
    assert aari1.id and zari.id and aari2.id
    _add(
        session,
        ReturnEntry(batch_id=aari1.id, pieces_returned=180, date=b),
        Rejection(
            batch_id=aari1.id, pieces=20, reason="maal kharab", material_returned=False, date=b
        ),
        Payment(contractor_id=ramesh.id, amount=D("400"), date=b),
        ReturnEntry(batch_id=zari.id, pieces_returned=150, date=d),
        Payment(contractor_id=ramesh.id, amount=D("300"), date=d),
        ReturnEntry(batch_id=aari2.id, pieces_returned=80, date=e),
        *(WorkDay(worker_id=worker_id, date=day) for day in (a, b, c, d, e)),
    )


def _seed_sethji(session: Session, worker_id: int, today: dt.date) -> None:
    given, back, paid = (_days_ago(today, n) for n in (40, 37, 36))
    sethji = Contractor(worker_id=worker_id, name="Sethji")
    _add(session, sethji)
    assert sethji.id is not None
    agarbatti = Batch(
        contractor_id=sethji.id,
        item="Agarbatti",
        pieces_in=1000,
        rate_per_piece=D("0.50"),
        date=given,
    )
    _add(session, agarbatti)
    assert agarbatti.id is not None
    _add(
        session,
        ReturnEntry(batch_id=agarbatti.id, pieces_returned=1000, date=back),
        Payment(contractor_id=sethji.id, amount=D("500"), date=paid),
        *(WorkDay(worker_id=worker_id, date=day) for day in (given, back, paid)),
    )


def reset_demo(session: Session, today: dt.date | None = None) -> Worker:
    """Wipe the demo worker's ledger (rehearsals add entries) and seed it again."""
    for worker in session.exec(select(Worker).where(Worker.is_demo)).all():
        contractor_ids = list(
            session.exec(select(Contractor.id).where(Contractor.worker_id == worker.id))
        )
        batch_ids = list(
            session.exec(select(Batch.id).where(col(Batch.contractor_id).in_(contractor_ids)))
        )
        session.exec(delete(ReturnEntry).where(col(ReturnEntry.batch_id).in_(batch_ids)))
        session.exec(delete(Rejection).where(col(Rejection.batch_id).in_(batch_ids)))
        session.exec(delete(Batch).where(col(Batch.id).in_(batch_ids)))
        session.exec(delete(Payment).where(col(Payment.contractor_id).in_(contractor_ids)))
        session.exec(delete(Contractor).where(col(Contractor.id).in_(contractor_ids)))
        session.exec(delete(WorkDay).where(WorkDay.worker_id == worker.id))
        session.exec(delete(VoiceLog).where(VoiceLog.worker_id == worker.id))
        session.delete(worker)
    session.commit()
    return seed_demo(session, today)

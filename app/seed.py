"""Demo ledger for "Sunita ben", and the same story from Rameshbhai's karkhana.

Dates are relative to today so the demo looks fresh on any judging day: Rameshbhai's
work falls on exactly 5 working days in the last 10 days (₹1,340 / 5 = ₹268/day), and
Sethji's clean agarbatti batch is over a month old so it stays out of that figure.
"""

import datetime as dt
from decimal import Decimal as D

from sqlmodel import Session, col, delete, select

from app import clock
from app.models import (
    Batch,
    Contractor,
    CustomerOrder,
    MaterialIssue,
    OrderCost,
    Payment,
    PaymentClaim,
    Rejection,
    ReturnEntry,
    ShareLink,
    VoiceLog,
    WorkDay,
    Worker,
)

DEMO_NAME = "Sunita ben"
DEMO_AREA = "Ahmedabad"
# Names in her script (Gujarati, Devanagari) for the demo book: name -> (gu, hi).
DEMO_SCRIPT_NAMES = {
    DEMO_NAME: ("સુનીતા બેન", "सुनीता बेन"),
    "Rameshbhai": ("રમેશભાઈ", "रमेशभाई"),
    "Sethji": ("શેઠજી", "सेठजी"),
}

# Anonymous sample workers in the same cluster, so the organiser view (which hides any
# group under 3 workers) has something to show. Each line:
# (contractor, item, pieces, rate, days ago, returned, rejected, material returned)
SAMPLES: tuple[tuple[tuple[str, str, int, str, int, int, int, bool], ...], ...] = (
    (("Rameshbhai", "Aari embroidery", 150, "3.00", 20, 150, 0, True),
     ("Rameshbhai", "Aari embroidery", 100, "2.50", 6, 90, 10, False),
     ("Sethji", "Agarbatti", 800, "0.50", 12, 800, 0, True)),
    (("Rameshbhai", "Aari embroidery", 120, "2.75", 9, 110, 5, True),
     ("Rameshbhai", "Zari border", 80, "4.00", 4, 80, 0, True)),
    (("Rameshbhai", "Aari embroidery", 200, "3.00", 25, 190, 10, True),
     ("Rameshbhai", "Aari embroidery", 150, "2.50", 7, 120, 15, False),
     ("Kantaben", "Papad", 300, "1.00", 3, 300, 0, True)),
    (("Sethji", "Agarbatti", 1000, "0.45", 10, 1000, 0, True),
     ("Kantaben", "Papad", 250, "1.10", 5, 250, 0, True),
     ("Rameshbhai", "Zari border", 60, "3.50", 8, 50, 10, False)),
)  # fmt: skip


def seed_demo(session: Session, today: dt.date | None = None) -> Worker:
    """Create the demo worker and ledger once; return the existing one if present."""
    existing = session.exec(select(Worker).where(Worker.is_demo, Worker.mode == "karigar")).first()
    if existing:
        if existing.area is None:  # demo created before Phase 7
            existing.area, existing.share_with_organiser = DEMO_AREA, True
        if existing.display_name_gu is None:  # demo created before names in her script
            _name_in_her_script(session, existing)
        session.add(existing)
        session.commit()
        return existing
    today = today or clock.today()
    # Hinglish so judges can read it; Settings switches to Gujarati in one tap.
    # Shares with the organiser so the demo organiser view has her numbers too.
    # A UPI ID so the hisaab link she sends shows a pay-by-UPI QR in the demo.
    # The munim speaks on opening in the demo; a real user turns that on herself.
    worker = Worker(name=DEMO_NAME, language="hinglish", is_demo=True, area=DEMO_AREA,
                    share_with_organiser=True, upi_id="sunitaben@okbank",
                    munim_autospeak=True)  # fmt: skip
    session.add(worker)
    session.flush()
    assert worker.id is not None
    _seed_rameshbhai(session, worker.id, today)
    _seed_sethji(session, worker.id, today)
    _name_in_her_script(session, worker)
    session.commit()
    return worker


def _name_in_her_script(session: Session, worker: Worker) -> None:
    """Fill the Gujarati / Devanagari names of the demo book (Sunita and her contractors)."""
    worker.display_name_gu, worker.display_name_hi = DEMO_SCRIPT_NAMES[DEMO_NAME]
    worker.munim_autospeak = True
    for c in session.exec(select(Contractor).where(Contractor.worker_id == worker.id)).all():
        if c.name in DEMO_SCRIPT_NAMES:
            c.display_name_gu, c.display_name_hi = DEMO_SCRIPT_NAMES[c.name]
            session.add(c)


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


def reset_demo(session: Session, today: dt.date | None = None, mode: str = "karigar") -> Worker:
    """Wipe one demo book (rehearsals add entries) and seed it again."""
    demos = select(Worker).where(Worker.is_demo, Worker.mode == mode)
    for worker in session.exec(demos).all():
        _wipe(session, worker)
    session.commit()
    return seed_karkhana_demo(session, today) if mode == "karkhana" else seed_demo(session, today)


def _wipe(session: Session, worker: Worker) -> None:
    contractor_ids = list(
        session.exec(select(Contractor.id).where(Contractor.worker_id == worker.id))
    )
    batch_ids = list(
        session.exec(select(Batch.id).where(col(Batch.contractor_id).in_(contractor_ids)))
    )
    order_ids = list(
        session.exec(select(CustomerOrder.id).where(CustomerOrder.worker_id == worker.id))
    )
    link_ids = list(session.exec(select(ShareLink.id).where(ShareLink.worker_id == worker.id)))
    session.exec(delete(PaymentClaim).where(col(PaymentClaim.share_link_id).in_(link_ids)))
    session.exec(delete(ShareLink).where(col(ShareLink.id).in_(link_ids)))
    session.exec(delete(ReturnEntry).where(col(ReturnEntry.batch_id).in_(batch_ids)))
    session.exec(delete(Rejection).where(col(Rejection.batch_id).in_(batch_ids)))
    session.exec(delete(MaterialIssue).where(col(MaterialIssue.batch_id).in_(batch_ids)))
    session.exec(delete(Batch).where(col(Batch.id).in_(batch_ids)))
    session.exec(delete(Payment).where(col(Payment.contractor_id).in_(contractor_ids)))
    session.exec(delete(OrderCost).where(col(OrderCost.order_id).in_(order_ids)))
    session.exec(delete(CustomerOrder).where(col(CustomerOrder.id).in_(order_ids)))
    session.exec(delete(Contractor).where(col(Contractor.id).in_(contractor_ids)))
    session.exec(delete(WorkDay).where(WorkDay.worker_id == worker.id))
    session.exec(delete(VoiceLog).where(VoiceLog.worker_id == worker.id))
    session.delete(worker)


KARKHANA_NAME = "Rameshbhai"
KARKHANA_BUSINESS = "Ramesh Embroidery Works"


def seed_karkhana_demo(session: Session, today: dt.date | None = None) -> Worker:
    """Rameshbhai's side of the same story (karkhana mode): Sunita ben is
    one of his karigars, and his book shows her due as the same ₹640 her book shows.
    One order is at risk (due in 2 days, 20 pieces still with Sunita), one is healthy."""
    existing = session.exec(select(Worker).where(Worker.is_demo, Worker.mode == "karkhana")).first()
    if existing:
        return existing
    today = today or clock.today()
    owner = Worker(name=KARKHANA_NAME, business_name=KARKHANA_BUSINESS, language="en",
                   mode="karkhana", is_demo=True, upi_id="rameshworks@okbank")  # fmt: skip
    _add(session, owner)
    assert owner.id is not None
    people = {
        name: Contractor(worker_id=owner.id, name=name, kind=kind)
        for name, kind in (("Sunita ben", "karigar"), ("Farida", "karigar"), ("Meena", "karigar"),
                           ("Meera Boutique", "buyer"), ("Sapna Sarees", "buyer"))
    }  # fmt: skip
    _add(session, *people.values())
    ids = {name: c.id or 0 for name, c in people.items()}
    _seed_orders(session, owner.id, ids, today)
    session.commit()
    return owner


def _seed_orders(session: Session, owner_id: int, ids: dict[str, int], today: dt.date) -> None:
    a, b, c, d, e = (_days_ago(today, n) for n in (8, 6, 4, 2, 1))
    meera = CustomerOrder(worker_id=owner_id, buyer_id=ids["Meera Boutique"],
                          item="Aari embroidery", quantity=120, sell_rate=D("6.00"),
                          due_date=today + dt.timedelta(days=2), created_at=d)  # fmt: skip
    sapna = CustomerOrder(worker_id=owner_id, buyer_id=ids["Sapna Sarees"], item="Zari border",
                          quantity=300, sell_rate=D("7.00"),
                          due_date=today + dt.timedelta(days=10), created_at=c)  # fmt: skip
    _add(session, meera, sapna)
    sunita, farida, meena = ids["Sunita ben"], ids["Farida"], ids["Meena"]
    # Sunita's three batches are the ones in her own book (same dates, rates, returns).
    aari1 = Batch(contractor_id=sunita, item="Aari embroidery", pieces_in=200,
                  rate_per_piece=D("3.00"), date=a)  # fmt: skip
    zari = Batch(contractor_id=sunita, item="Zari border", pieces_in=150,
                 rate_per_piece=D("4.00"), date=c, order_id=sapna.id)  # fmt: skip
    aari2 = Batch(contractor_id=sunita, item="Aari embroidery", pieces_in=100,
                  rate_per_piece=D("2.50"), date=d, order_id=meera.id)  # fmt: skip
    farida_aari = Batch(contractor_id=farida, item="Aari embroidery", pieces_in=20,
                        rate_per_piece=D("3.00"), date=d, order_id=meera.id)  # fmt: skip
    # Out for 6 days with 90 pieces still with Meena: the vasooli queue's work reminder.
    meena_zari = Batch(contractor_id=meena, item="Zari border", pieces_in=150,
                       rate_per_piece=D("4.00"), date=b, order_id=sapna.id)  # fmt: skip
    _add(session, aari1, zari, aari2, farida_aari, meena_zari)
    _add(
        session,
        ReturnEntry(batch_id=aari1.id or 0, pieces_returned=180, date=b),
        Rejection(
            batch_id=aari1.id or 0, pieces=20, reason="maal kharab", material_returned=False, date=b
        ),
        ReturnEntry(batch_id=zari.id or 0, pieces_returned=150, date=d),
        ReturnEntry(batch_id=aari2.id or 0, pieces_returned=80, date=e),
        ReturnEntry(batch_id=farida_aari.id or 0, pieces_returned=20, date=e),
        ReturnEntry(batch_id=meena_zari.id or 0, pieces_returned=60, date=e),
        Payment(contractor_id=sunita, amount=D("400"), date=b),
        Payment(contractor_id=sunita, amount=D("300"), date=d),
        Payment(contractor_id=meena, amount=D("100"), date=e),
        Payment(contractor_id=ids["Meera Boutique"], amount=D("300"), date=d, order_id=meera.id),
        Payment(contractor_id=ids["Sapna Sarees"], amount=D("1000"), date=c, order_id=sapna.id),
        OrderCost(order_id=meera.id or 0, description="Dhaga", amount=D("100"), date=d),
        OrderCost(order_id=sapna.id or 0, description="Kapda", amount=D("150"), date=c),
        # Farida's work is all back but the silk is not: the amber material alert.
        MaterialIssue(batch_id=farida_aari.id or 0, material="Silk", quantity=D("2"),
                      unit="meter", date=d),
        MaterialIssue(batch_id=meena_zari.id or 0, material="Zari dhaga", quantity=D("1"),
                      unit="kg", returned_quantity=D("0.25"), date=b),
    )  # fmt: skip


def seed_samples(session: Session, today: dt.date | None = None) -> None:
    """Create the anonymous sample cluster once (they can never log in)."""
    if session.exec(select(Worker).where(Worker.is_sample)).first():
        return
    today = today or clock.today()
    for n, lines in enumerate(SAMPLES, start=1):
        worker = Worker(name=f"Sample {n}", area=DEMO_AREA, is_sample=True,
                        share_with_organiser=True)  # fmt: skip
        _add(session, worker)
        assert worker.id is not None
        contractors: dict[str, int] = {}
        for name, item, pieces, rate, ago, returned, rejected, material in lines:
            if name not in contractors:
                contractor = Contractor(worker_id=worker.id, name=name)
                _add(session, contractor)
                assert contractor.id is not None
                contractors[name] = contractor.id
            _sample_batch(session, contractors[name], item, pieces, D(rate),
                          _days_ago(today, ago), returned, rejected, material)  # fmt: skip
    session.commit()


def _sample_batch(
    session: Session, contractor_id: int, item: str, pieces: int, rate: D, on: dt.date,
    returned: int, rejected: int, material: bool,
) -> None:  # fmt: skip
    batch = Batch(contractor_id=contractor_id, item=item, pieces_in=pieces, rate_per_piece=rate,
                  date=on)  # fmt: skip
    _add(session, batch)
    assert batch.id is not None
    back = on + dt.timedelta(days=2)
    _add(session, ReturnEntry(batch_id=batch.id, pieces_returned=returned, date=back))
    if rejected:
        _add(session, Rejection(batch_id=batch.id, pieces=rejected, date=back,
                                material_returned=material))  # fmt: skip

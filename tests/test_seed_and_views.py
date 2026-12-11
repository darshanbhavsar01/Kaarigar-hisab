"""Seed + view service: the demo numbers survive the round trip through SQLite."""

import datetime as dt
from decimal import Decimal as D

from sqlmodel import Session, select

from app.i18n import get_strings
from app.ledger import engine as le
from app.models import Batch, Contractor, Payment, ReturnEntry, WorkDay, Worker
from app.schemas import Status
from app.seed import seed_demo
from app.services import ledger_view

T = get_strings("en")
TODAY = dt.date(2026, 12, 13)


def _demo(session: Session) -> Worker:
    worker = seed_demo(session, today=TODAY)
    assert worker.id is not None
    return worker


def test_seed_is_idempotent(session: Session) -> None:
    first, second = _demo(session), seed_demo(session)
    assert first.id == second.id
    assert len(session.exec(select(Contractor)).all()) == 2


def test_decimal_round_trips_exactly(session: Session) -> None:
    _demo(session)
    session.expire_all()
    rates = sorted(b.rate_per_piece for b in session.exec(select(Batch)))
    assert rates == [D("0.50"), D("2.50"), D("3.00"), D("4.00")]
    assert all(isinstance(p.amount, D) for p in session.exec(select(Payment)))


def test_demo_has_five_working_days_in_last_ten(session: Session) -> None:
    worker = _demo(session)
    days = session.exec(select(WorkDay).where(WorkDay.worker_id == worker.id)).all()
    recent = [d for d in days if d.date >= TODAY - dt.timedelta(days=10)]
    assert len(recent) == 5


def test_demo_ledger_matches_spec(session: Session) -> None:
    worker = _demo(session)
    ramesh, sethji = ledger_view.load_ledgers(session, worker.id)
    s = le.summarize(ramesh.batch_inputs(), ramesh.payment_inputs())
    assert (s.earned, s.paid, s.due) == (D("1340.00"), D("700.00"), D("640.00"))
    s2 = le.summarize(sethji.batch_inputs(), sethji.payment_inputs())
    assert s2.due == D("0.00")
    recent_earnings = le.earnings_between(
        ramesh.batch_inputs() + sethji.batch_inputs(), TODAY - dt.timedelta(days=10), TODAY
    )
    assert recent_earnings == D("1340.00")


def test_home_view(session: Session) -> None:
    worker = _demo(session)
    view = ledger_view.home_view(session, worker.id, worker.name, T)
    assert view.total_due == D("640.00")
    assert view.contractors_with_due == 1
    assert [a.text for a in view.alerts] == [
        "Aari embroidery (5 Dec): 20 rejected pieces, material not returned",
        "Aari embroidery: rate cut from ₹3.00 to ₹2.50",
    ]
    assert len(view.recent) == 3  # Home stays short; the rest is on /activity
    assert view.recent[0].text == "80 pieces returned to Rameshbhai"
    assert [c.name for c in view.contractors] == ["Rameshbhai", "Sethji"]  # most due first
    all_rows = ledger_view.all_activity(ledger_view.load_ledgers(session, worker.id), T)
    assert len(all_rows) > 5 and all_rows[:3] == view.recent


def test_contractor_cards_sorted_by_due_with_status(session: Session) -> None:
    worker = _demo(session)
    cards = ledger_view.contractor_cards(session, worker.id, T)
    assert [(c.name, c.due, c.status) for c in cards] == [
        ("Rameshbhai", D("640.00"), Status.AT_RISK),
        ("Sethji", D("0.00"), Status.SETTLED),
    ]
    assert cards[0].items == ["Aari embroidery", "Zari border"]
    assert ledger_view.contractor_cards(session, worker.id, T, "seth")[0].name == "Sethji"
    assert ledger_view.contractor_cards(session, worker.id, T, "nobody") == []


def test_contractor_detail(session: Session) -> None:
    worker = _demo(session)
    ramesh = ledger_view.load_ledgers(session, worker.id)[0]
    d = ledger_view.contractor_detail(session, worker.id, ramesh.id, T)
    assert d is not None
    # One of each kind first (the page shows two), so the rate cut is never hidden.
    assert [a.text for a in d.alerts] == [
        "Aari embroidery (5 Dec): 20 rejected pieces, material not returned",
        "Aari embroidery: rate cut from ₹3.00 to ₹2.50",
        "10% rejected in the Aari embroidery (5 Dec) batch",
    ]
    newest, _, oldest = d.batches
    assert (newest.rate, newest.pending, newest.bar, newest.alert_severity) == (
        D("2.50"), 20, (80, 0, 20), "warning",
    )  # fmt: skip
    assert (oldest.bar, oldest.alert_severity) == ((90, 10, 0), "danger")
    assert [p.amount for p in d.payments] == [D("300"), D("400")]


def test_contractor_detail_of_other_worker_is_none(session: Session) -> None:
    worker = _demo(session)
    other = Worker(name="Asha")
    session.add(other)
    session.commit()
    ramesh = ledger_view.load_ledgers(session, worker.id)[0]
    assert ledger_view.contractor_detail(session, other.id, ramesh.id, T) is None


def test_status_due_and_advance(session: Session) -> None:
    worker = Worker(name="Asha")
    session.add(worker)
    session.flush()
    for name, returned, paid in (("Due Seth", 50, "10"), ("Advance Seth", 0, "200")):
        c = Contractor(worker_id=worker.id, name=name)
        session.add(c)
        session.flush()
        b = Batch(contractor_id=c.id, item="Papad", pieces_in=50, rate_per_piece=D("2"),
                  date=TODAY)  # fmt: skip
        session.add(b)
        session.flush()
        if returned:
            session.add(ReturnEntry(batch_id=b.id, pieces_returned=returned, date=TODAY))
        session.add(Payment(contractor_id=c.id, amount=D(paid), date=TODAY))
    session.commit()
    cards = ledger_view.contractor_cards(session, worker.id, T)
    assert [(c.name, c.due, c.status) for c in cards] == [
        ("Due Seth", D("90.00"), Status.DUE),
        ("Advance Seth", D("-200.00"), Status.SETTLED),
    ]
    view = ledger_view.home_view(session, worker.id, worker.name, T)
    # An advance from one contractor never hides what another one owes.
    assert view.total_due == D("90.00")


def test_alert_text_all_kinds_in_gujarati(session: Session) -> None:
    from app.ledger.alerts import HighRejection

    gu = get_strings("gu")
    text = ledger_view.alert_text(HighRejection(1, D("0.12")), gu, {})
    assert text == "કુલ 12% પીસ રિજેક્ટ થયા"


def test_top_alerts_prefers_variety_after_live_demo() -> None:
    from app.schemas import AlertView

    def a(sev: str, kind: str, batch: int | None) -> AlertView:
        return AlertView(sev, f"{kind}-{batch}", 1, "R", batch, kind=kind)

    after_demo = [
        a("danger", "UnreturnedMaterial", 1), a("danger", "HighRejection", 1),
        a("danger", "UnreturnedMaterial", 4), a("danger", "HighRejection", 4),
        a("warning", "RateCut", 3),
    ]  # fmt: skip
    picked = ledger_view.top_alerts(after_demo)
    assert [x.text for x in picked] == ["UnreturnedMaterial-1", "RateCut-3"]
    only_red = [a("danger", "UnreturnedMaterial", 1), a("danger", "UnreturnedMaterial", 4)]
    assert len(ledger_view.top_alerts(only_red)) == 2  # fills up when there is no variety

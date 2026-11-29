"""Phase 4/5 screens and answers on the demo ledger: questions, earnings, statement."""

import datetime as dt
from decimal import Decimal as D
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.i18n import get_strings
from app.models import Payment, Worker
from app.schemas import ParsedEvent
from app.seed import seed_demo
from app.services import queries
from app.services.earnings import earnings_view
from app.services.ledger_view import load_ledgers
from app.services.statements import build_statement, whatsapp_link

TODAY = dt.date(2026, 12, 13)
T = get_strings("hinglish")


@pytest.fixture
def demo(session: Session) -> int:
    worker = seed_demo(session, today=TODAY)
    assert worker.id is not None
    return worker.id


# --- Earnings and fair wage ---


def test_month_earnings_and_fair_wage(session: Session, demo: int) -> None:
    e = earnings_view(session, demo, "month", T, TODAY)
    assert (e.days, e.total, e.working_days, e.average) == (30, D("1340.00"), 5, D("268.00"))
    assert e.fair is not None and e.fair.ratio == D("0.5110")
    assert e.meter_pct == 51
    assert e.sentence == "Aapki roz ki ausat kamai ₹268, nyuntam vetan ₹524.50 ka 51.1% hai."
    assert "Gujarat Zone I" in e.note
    assert e.by_contractor == [("Rameshbhai", D("1340.00"))]
    assert e.speech.startswith("पिछले 30 दिन में 1340 रुपये कमाए, रोज़ का औसत 268 रुपये।")
    assert "524 रुपये 50 पैसे" in e.speech


def test_week_window_and_unknown_period(session: Session, demo: int) -> None:
    week = earnings_view(session, demo, "week", T, TODAY)
    assert (week.days, week.total, week.working_days, week.average) == (
        7, D("1340.00"), 4, D("335.00"),
    )  # fmt: skip
    assert earnings_view(session, demo, "decade", T, TODAY).period == "month"


def test_no_work_days_means_no_fair_wage(session: Session) -> None:
    worker = Worker(name="Asha")
    session.add(worker)
    session.commit()
    e = earnings_view(session, worker.id, "month", T, TODAY)
    assert (e.total, e.fair, e.meter_pct, e.sentence, e.by_contractor) == (D("0"), None, 0, "", [])


# --- Spoken questions ---


def ask(session: Session, worker_id: int, **kw) -> queries.QueryAnswer:
    return queries.answer(session, worker_id, ParsedEvent(event_type="query", **kw), T, TODAY)


def test_due_for_named_contractor_includes_insights(session: Session, demo: int) -> None:
    a = ask(session, demo, query_type="due", contractor_name="Ramesh bhai")
    assert (a.title, a.value, a.link) == ("Rameshbhai · Baaki", "₹640", "/contractors/1")
    assert a.lines == ["Aari embroidery (5 Dec): 20 reject piece ka maal wapas nahi mila",
                       "Aari embroidery: bhaav ₹3.00 se ₹2.50 ho gaya"]  # fmt: skip
    assert a.speech.startswith("Rameshbhai के 640 रुपये बाकी हैं।")
    assert "भाव ₹3.00 से ₹2.50" in a.speech


def test_due_without_name_is_total(session: Session, demo: int) -> None:
    a = ask(session, demo, query_type="due")
    assert (a.title, a.value, a.lines) == ("Kul baaki", "₹640", ["Rameshbhai: ₹640"])
    assert a.speech == "कुल 640 रुपये बाकी हैं।"


def test_earnings_and_top_rejection_questions(session: Session, demo: int) -> None:
    month = ask(session, demo, query_type="earnings_month")
    assert (month.value, month.link) == ("₹1,340", "/earnings")
    top = ask(session, demo, query_type="top_rejection")
    assert (top.value, top.lines) == ("4.7%", ["Rameshbhai"])
    assert top.speech == "सबसे ज़्यादा रिजेक्ट Rameshbhai करते हैं: 4.7%।"


def test_top_rejection_when_none(session: Session) -> None:
    worker = Worker(name="Asha")
    session.add(worker)
    session.commit()
    a = ask(session, worker.id, query_type="top_rejection")
    assert (a.value, a.lines) == ("0%", ["Abhi koi reject nahi."])


# --- WhatsApp statement ---


def test_statement_hinglish_is_polite_and_complete(session: Session, demo: int) -> None:
    ramesh = load_ledgers(session, demo)[0]
    text = build_statement(ramesh, "Sunita ben", "hinglish")
    assert text.startswith("Namaste Rameshbhai,\nAapke saath mere kaam ka hisaab")
    assert "• 5 Dec Aari embroidery: 200 liye, 180 wapas, 20 reject, bhaav ₹3.00" in text
    assert "• 11 Dec Aari embroidery: 100 liye, 80 wapas, 20 baaki, bhaav ₹2.50" in text
    assert "Kul kaam: ₹1,340\nKul mila: ₹700\nBaaki: ₹640" in text
    for word in ("cheat", "galat", "chori", "dhokha", "rate cut", "kharab"):
        assert word not in text.lower()


def test_statement_gujarati_and_settled(session: Session, demo: int) -> None:
    sethji = load_ledgers(session, demo)[1]
    text = build_statement(sethji, "Sunita ben", "gu")
    assert text.startswith("નમસ્તે Sethji,")
    assert "હિસાબ પૂરો છે." in text and "આભાર." in text


def test_statement_shows_only_agreed_deductions(session: Session, demo: int) -> None:
    session.add(Payment(contractor_id=1, amount=D("100"), date=TODAY, deduction_amount=D("50"),
                        deduction_reason="advance", deduction_agreed=True))  # fmt: skip
    session.add(Payment(contractor_id=1, amount=D("10"), date=TODAY, deduction_amount=D("30"),
                        deduction_agreed=False))  # fmt: skip
    session.commit()
    text = build_statement(load_ledgers(session, demo)[0], "Sunita ben", "hinglish")
    assert "₹100 (₹50 advance kaata)" in text
    assert "• 13 Dec: ₹10\n" in text  # disputed ₹30 deduction is not mentioned
    assert "(₹30" not in text
    assert "Kul mila: ₹860" in text  # 700 + 100 + 10 paid + 50 agreed


def test_whatsapp_link() -> None:
    assert whatsapp_link("Namaste ji", None) == "https://wa.me/?text=Namaste%20ji"
    assert whatsapp_link("x", "98765 43210").startswith("https://wa.me/919876543210?")
    assert whatsapp_link("x", "+91 98765 43210").startswith("https://wa.me/919876543210?")


# --- Pages ---


def test_share_page_with_language_toggle(demo_client: TestClient) -> None:
    html = demo_client.get("/share/1").text
    assert "WhatsApp par bhejo" in html and "Namaste Rameshbhai," in html
    gu = demo_client.get("/share/1?lang=gu").text
    assert "નમસ્તે Rameshbhai," in gu and "WhatsApp par bhejo" in gu  # UI stays Hinglish
    link = gu.split('href="https://wa.me/')[1].split('"')[0]
    assert "નમસ્તે" in unquote(link)
    assert demo_client.get("/share/999").status_code == 404
    assert "/share/1" in demo_client.get("/contractors/1").text


def test_earnings_page(demo_client: TestClient) -> None:
    html = demo_client.get("/earnings").text
    assert "₹1,340" in html and "₹268" in html and "51.1%" in html and 'aria-valuenow="51"' in html
    assert "4 kaam ke din" in demo_client.get("/earnings?period=week").text


def test_question_in_composer_gets_spoken_answer(demo_client: TestClient) -> None:
    from app.ai.extract import get_extractor
    from app.main import app

    event = ParsedEvent(event_type="query", query_type="due", contractor_name="Rameshbhai")
    app.dependency_overrides[get_extractor] = lambda: lambda text, c, i: event
    try:
        html = demo_client.post("/compose", data={"text": "Rameshbhai ke kitne baaki?"}).text
    finally:
        app.dependency_overrides.pop(get_extractor)
    assert "₹640" in html and "/tts?key=" in html and "$el.click()" in html  # autoplays


def test_reset_demo_restores_seed_and_is_demo_only(demo_client: TestClient) -> None:
    from app.db import get_engine

    with Session(get_engine()) as s:
        s.add(Payment(contractor_id=1, amount=D("640"), date=TODAY))
        s.commit()
    assert "₹0" in demo_client.get("/").text
    response = demo_client.post("/settings/reset-demo", follow_redirects=False)
    assert response.status_code == 303
    assert "₹640" in demo_client.get("/").text
    assert "Demo dobara shuru karo" in demo_client.get("/settings").text
    demo_client.post("/onboarding", data={"lang": "hinglish", "name": "Asha"})
    assert "Demo dobara" not in demo_client.get("/settings").text
    assert demo_client.post("/settings/reset-demo").status_code == 403


def test_statement_without_payments(session: Session) -> None:
    from app.models import Batch, Contractor

    worker = Worker(name="Asha")
    session.add(worker)
    session.flush()
    kanta = Contractor(worker_id=worker.id, name="Kantaben")
    session.add(kanta)
    session.flush()
    session.add(Batch(contractor_id=kanta.id, item="Papad", pieces_in=50,
                      rate_per_piece=D("1"), date=TODAY))  # fmt: skip
    session.commit()
    text = build_statement(load_ledgers(session, worker.id)[0], "Asha", "hi")
    assert "\nमिला:\n" not in text and "50 बाकी" in text and "हिसाब पूरा है।" in text


def test_name_in_sentence_is_used_when_model_leaves_it_out(session: Session, demo: int) -> None:
    event = ParsedEvent(event_type="query", query_type="due")
    a = queries.answer(session, demo, event, T, TODAY, "Rameshbhai ke kitne baaki hai?")
    assert a.title == "Rameshbhai · Baaki"
    total = queries.answer(session, demo, event, T, TODAY, "kul kitna baaki hai?")
    assert total.title == "Kul baaki"

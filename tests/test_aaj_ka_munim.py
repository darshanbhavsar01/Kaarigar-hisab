"""Phase 12, Aaj Ka Munim: morning brief, vasooli queue, and his business questions."""

import datetime as dt
import html
import json
import re
from collections.abc import Iterator
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import clock
from app.ai.extract import get_extractor
from app.ai.prompts import build_system_prompt
from app.i18n import get_strings
from app.main import app
from app.models import Contractor, CustomerOrder, ShareLink, Worker, utcnow
from app.schemas import ParsedActions, ParsedEvent
from app.services import brief, sharing, vasooli
from app.services.ledger_view import load_ledgers
from tests.auth_helpers import new_worker

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
TODAY = clock.today()
FIXTURES = Path(__file__).parent / "fixtures" / "extract_munim"
BLAME = ("cheat", "theft", "galat", "chor", "dhokha", "wrong")


class Scripted:
    def __init__(self) -> None:
        self.result = ParsedActions()

    def __call__(self, text: str, names: list[str], items: list[str], mode: str = "karigar"):
        return self.result


@pytest.fixture
def owner(client: TestClient) -> TestClient:
    client.post("/onboarding/demo", data={"who": "karkhana"})
    return client


@pytest.fixture
def voice() -> Iterator[Scripted]:
    v = Scripted()
    app.dependency_overrides[get_extractor] = lambda: v
    yield v
    app.dependency_overrides.pop(get_extractor)


def demo(session: Session, mode: str) -> Worker:
    return session.exec(select(Worker).where(Worker.is_demo, Worker.mode == mode)).one()


def ask(client: TestClient, voice: Scripted, kind: str, name: str | None = None) -> str:
    q = ParsedEvent(event_type="query", query_type=kind, contractor_name=name)  # type: ignore[arg-type]
    voice.result = ParsedActions(actions=[q])
    return html.unescape(client.post("/compose", data={"text": "x"}, headers=HOME).text)


def set_lang(session: Session, worker: Worker, lang: str) -> None:
    worker.language = lang
    session.add(worker)
    session.commit()


def move_meera_due(session: Session, days: int) -> None:
    meera = session.exec(select(CustomerOrder).where(CustomerOrder.quantity == 120)).one()
    meera.due_date = TODAY + dt.timedelta(days=days)
    session.add(meera)
    session.commit()


# --- Morning brief ---


def test_her_brief_in_every_language(session: Session, client: TestClient) -> None:
    worker = demo(session, "karigar")
    ledgers = load_ledgers(session, worker.id or 0)
    expected = {
        "hinglish": "Rameshbhai ke ₹640 baaki hain; aakhri payment 2 din pehle.",
        "en": "Rameshbhai owes you ₹640; last payment 2 days ago.",
        "hi": "Rameshbhai के ₹640 बाकी हैं; आखिरी पेमेंट 2 दिन पहले।",
        "gu": "Rameshbhai પાસે ₹640 બાકી છે; છેલ્લું પેમેન્ટ 2 દિવસ પહેલાં.",
    }
    for lang, first in expected.items():
        b = brief.build("karigar", ledgers, get_strings(lang), TODAY)
        assert b is not None and b.lines[0] == first
        assert b.lines[1] == get_strings(lang)["brief_settled"].format(names="Sethji")
        assert "₹" not in b.speech  # the voice says rupees, never the symbol
    hinglish = brief.build("karigar", ledgers, get_strings("hinglish"), TODAY)
    assert hinglish and "बाकी" in hinglish.speech  # Hinglish is spoken from the Hindi strings
    assert brief.build("karigar", [], get_strings("en"), TODAY) is None


def test_her_brief_without_payments_and_many_dues(session: Session, client: TestClient) -> None:
    worker = demo(session, "karigar")
    ledgers = load_ledgers(session, worker.id or 0)
    for x in ledgers:
        x.payments.clear()  # in memory only: nobody has paid yet
    for n in range(3):
        extra = load_ledgers(session, worker.id or 0)[0]
        extra.contractor = Contractor(id=900 + n, worker_id=worker.id or 0, name=f"Seth {n}")
        ledgers.append(extra)
    b = brief.build("karigar", ledgers, get_strings("en"), TODAY)
    assert b is not None
    assert b.lines[0].endswith("owes you ₹1,340.") and "last payment" not in b.lines[0]
    assert get_strings("en")["brief_more_due"].format(n=2) in b.lines


def test_his_brief(owner: TestClient, session: Session) -> None:
    ledgers = load_ledgers(session, demo(session, "karkhana").id or 0)
    b = brief.build("karkhana", ledgers, get_strings("en"), TODAY)
    assert b is not None and b.lines == [
        "Meera Boutique's delivery is in 2 days, 20 pieces left.",
        "Sunita ben still has 20 pieces.",
        "Farida still has 2 meter of Silk from finished work.",
        "To receive ₹1,520, to pay ₹840.",
    ]
    gu = brief.build("karkhana", ledgers, get_strings("gu"), TODAY)
    assert gu and gu.lines[0] == "Meera Boutique ની ડિલિવરી 2 દિવસમાં છે, 20 પીસ બાકી."


@pytest.mark.parametrize(
    ("days", "line"),
    [
        (0, "Meera Boutique's delivery is today, 20 pieces left."),
        (1, "Meera Boutique's delivery is tomorrow, 20 pieces left."),
        (-3, "Meera Boutique's order is 3 days late, 20 pieces left."),
        (5, "All 2 orders are on time."),
    ],
)
def test_his_brief_by_delivery_day(
    owner: TestClient, session: Session, days: int, line: str
) -> None:
    move_meera_due(session, days)
    ledgers = load_ledgers(session, demo(session, "karkhana").id or 0)
    b = brief.build("karkhana", ledgers, get_strings("en"), TODAY)
    assert b is not None and b.lines[0] == line


def test_his_brief_plays_by_itself_once_a_day(client: TestClient) -> None:
    first = client.post("/onboarding/demo", data={"who": "karkhana"})  # lands on Home
    section = first.text.split('id="brief"')[1].split("</section>")[0]
    assert "x-init" in section
    assert f"brief_day={TODAY.isoformat()}" in first.headers["set-cookie"]
    again = client.get("/").text.split('id="brief"')[1].split("</section>")[0]
    assert "x-init" not in again and get_strings("en")["listen"] in again
    assert brief.should_autoplay(None, TODAY)
    assert not brief.should_autoplay(TODAY.isoformat(), TODAY)
    assert brief.should_autoplay((TODAY - dt.timedelta(days=1)).isoformat(), TODAY)


def strip_of(client: TestClient) -> str:
    return client.get("/").text.split('id="munim"')[1].split("</section>")[0]


def test_her_munim_speaks_on_first_tap_only_if_turned_on(demo_client: TestClient) -> None:
    strip = strip_of(demo_client)
    assert "Rameshbhai ke paas ₹640 baaki." in strip and "2 baatein dhyan dijiye." in strip
    # The demo has it on: it waits for her first tap (never plays on load), skips taps on
    # the mic (data-quiet), and speaks at most once a day on this phone.
    assert "pointerup" in strip and "[data-quiet]" in strip and TODAY.isoformat() in strip
    assert "$nextTick(() => $el.click())" not in strip
    demo_client.post("/settings/munim-voice", data={"on": "no"})
    off = strip_of(demo_client)
    assert "pointerup" not in off and "/tts?key=" in off  # still plays when she taps it
    demo_client.post("/settings/munim-voice", data={"on": "yes"})
    assert "pointerup" in strip_of(demo_client)


def test_new_worker_munim_is_quiet_by_default(client: TestClient, session: Session) -> None:
    from tests.auth_helpers import login

    login(client)
    home = client.post("/onboarding", data={"lang": "hinglish", "name": "Meena",
                                            "sheth": "Kantaben"}).text  # fmt: skip
    worker = session.exec(select(Worker).where(Worker.name == "Meena")).one()
    assert worker.munim_autospeak is False
    strip = home.split('id="munim"')[1].split("</section>")[0]
    assert "Sab hisaab saaf hai." in strip and "pointerup" not in strip


# --- Vasooli queue ---


def no_blame(text: str) -> bool:
    return not any(word in text.casefold() for word in BLAME)


def test_her_queue_and_reminder(demo_client: TestClient, session: Session) -> None:
    home = demo_client.get("/").text
    assert 'href="/vasooli"' in home and "Yaad dilana hai: 1" in home
    page = html.unescape(demo_client.get("/vasooli").text)
    assert "₹640 baaki · aakhri payment 2 din pehle" in page
    message = "Namaste Rameshbhai, ek yaad: hamare hisaab mein ₹640 baaki hain."
    assert message in page and no_blame(page)
    link = re.search(r'href="(https://wa\.me/[^"]+)"', page)
    assert link and message in unquote(link.group(1))


def test_her_queue_uses_and_chases_sent_links(demo_client: TestClient, session: Session) -> None:
    worker = demo(session, "karigar")
    ledgers = {x.contractor.name: x for x in load_ledgers(session, worker.id or 0)}
    long_ago = utcnow() - dt.timedelta(days=5)
    ramesh = sharing.create_link(session, worker, ledgers["Rameshbhai"], "hinglish", utcnow())
    sharing.create_link(session, worker, ledgers["Sethji"], "hinglish", long_ago)
    t = get_strings("hinglish")
    rows = vasooli.queue(session, worker, t, lambda pid: f"https://x/p/{pid}", utcnow())
    by_name = {r.name: r for r in rows}
    assert f"https://x/p/{ramesh.public_id}" in by_name["Rameshbhai"].message
    sethji = by_name["Sethji"]  # settled, but his hisaab link waits 5 days for a reply
    assert sethji.kind == "link" and sethji.reason == t["vasooli_link_reason"].format(days=5)
    assert [r.name for r in rows] == ["Sethji", "Rameshbhai"]  # longest wait first
    answered = session.exec(
        select(ShareLink).where(ShareLink.contractor_id == sethji.contractor_id)
    ).one()
    answered.response = "agreed"
    session.add(answered)
    session.commit()
    rows = vasooli.queue(session, worker, t, lambda pid: pid, utcnow())
    assert [r.name for r in rows] == ["Rameshbhai"]


def test_his_queue_work_and_overdue_bill(owner: TestClient, session: Session) -> None:
    page = html.unescape(owner.get("/vasooli").text)
    assert "Meena" in page and "90 pieces of Zari border out for 6 days" in page
    assert "when will they be ready? Thank you, Ramesh Embroidery Works" in page
    move_meera_due(session, -2)
    page = html.unescape(owner.get("/vasooli").text)
    assert "₹420 to receive · delivery was 2 days ago" in page
    assert re.search(r'action="/orders/\d+/send"', page)  # no bill link yet: send the bill
    order_id = re.search(r'action="/orders/(\d+)/send"', page).group(1)  # type: ignore[union-attr]
    owner.post(f"/orders/{order_id}/send", data={"lang": "en"}, follow_redirects=False)
    page = html.unescape(owner.get("/vasooli").text)
    assert not re.search(r'action="/orders/\d+/send"', page)
    assert "The hisaab is here: http://testserver/p/" in page and no_blame(page)


def new_book(client: TestClient) -> None:
    client.cookies.clear()
    new_worker(client, "Asha", "en", "karkhana")


def test_empty_queue(owner: TestClient) -> None:
    new_book(owner)
    assert get_strings("en")["vasooli_empty"] in owner.get("/vasooli").text
    assert 'href="/vasooli"' not in owner.get("/").text and 'id="brief"' not in owner.get("/").text


# --- Questions ---


@pytest.mark.parametrize("lang", ["hinglish", "hi", "gu", "en"])
def test_his_four_questions(
    owner: TestClient, voice: Scripted, session: Session, lang: str
) -> None:
    set_lang(session, demo(session, "karkhana"), lang)
    t = get_strings(lang)
    late = ask(owner, voice, "late_orders")
    assert (
        t["q_late_title"] in late
        and t["brief_due_soon"].format(buyer="Meera Boutique", short=20, days=2) in late
    )
    profit = ask(owner, voice, "profit_month")
    assert t["q_profit_title"] in profit and "₹1,060" in profit and t["q_profit_note"] in profit
    best = ask(owner, voice, "best_karigar")
    assert (
        t["q_best_title"] in best
        and t["q_best_line"].format(name="Farida", on_time="100%", reject="0%") in best
    )
    owes = ask(owner, voice, "who_owes_most")
    assert t["q_owes_most_title"] in owes and "₹1,100" in owes and "Sapna Sarees" in owes
    assert "Meera Boutique: ₹420" in owes


def test_his_due_questions(owner: TestClient, voice: Scripted) -> None:
    total = ask(owner, voice, "due")
    assert "₹1,520" in total and "To pay: ₹840" in total
    assert "Meera Boutique · To receive" in ask(owner, voice, "due", "Meera Boutique")
    assert "₹420" in ask(owner, voice, "due", "Meera Boutique")
    sunita = ask(owner, voice, "due", "Sunita ben")
    assert "Sunita ben · To pay" in sunita and "₹640" in sunita
    assert "₹1,520" in ask(owner, voice, "earnings_month")  # her question means lena here


def test_questions_with_nothing_to_say(owner: TestClient, voice: Scripted) -> None:
    new_book(owner)
    t = get_strings("en")
    assert t["q_no_late"] in ask(owner, voice, "late_orders")
    assert t["q_no_orders"] in ask(owner, voice, "profit_month")
    assert t["q_no_karigar_data"] in ask(owner, voice, "best_karigar")
    assert t["q_nobody_owes"] in ask(owner, voice, "who_owes_most")


def test_her_who_owes_most(demo_client: TestClient, voice: Scripted) -> None:
    answer = ask(demo_client, voice, "who_owes_most")
    assert "Sabse zyada baaki" in answer and "₹640" in answer and "Rameshbhai" in answer
    assert 'href="/contractors/' in answer
    # A karkhana-only question in her book falls back to what she is owed in total.
    assert get_strings("hinglish")["total_due"] in ask(demo_client, voice, "late_orders")


def test_prompt_lists_the_new_questions() -> None:
    his = build_system_prompt([], [], "karkhana")
    for kind in ("late_orders", "profit_month", "best_karigar", "who_owes_most"):
        assert kind in his
    hers = build_system_prompt([], [])
    assert "who_owes_most" in hers and "best_karigar" not in hers


def test_recorded_questions_mean_what_was_asked() -> None:
    expected = {
        "late_orders_hinglish": "late_orders",
        "profit_month_gu": "profit_month",
        "best_karigar_hi": "best_karigar",
        "who_owes_most_hinglish": "who_owes_most",
        "who_owes_most_gu_hers": "who_owes_most",
    }
    for name, kind in expected.items():
        data = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))["output"]
        actions = ParsedActions.model_validate(data).actions
        assert [(a.event_type, a.query_type) for a in actions] == [("query", kind)], name


def test_money_in_answers_is_decimal_exact(owner: TestClient, session: Session) -> None:
    ledgers = load_ledgers(session, demo(session, "karkhana").id or 0)
    from app.services.munim_answers import karigar_scores

    scores = karigar_scores(ledgers, TODAY)
    assert scores["Farida"].on_time == D("1.0000") and scores["Meena"].on_time is None


def test_queue_says_paid_today_not_zero_days(
    demo_client: TestClient, voice: Scripted, session: Session
) -> None:
    pay = ParsedEvent(event_type="payment", contractor_name="Rameshbhai", amount=100)
    voice.result = ParsedActions(actions=[pay])
    sheet = demo_client.post("/compose", data={"text": "x"}, headers=HOME).text
    token = re.search(r'name="token" value="([^"]+)"', sheet).group(1)  # type: ignore[union-attr]
    demo_client.post("/compose/confirm", data={"token": token}, headers=HOME)
    page = html.unescape(demo_client.get("/vasooli").text)
    assert "₹540 baaki · aaj kuch payment mila" in page and "0 din" not in page

"""Phase 11: karkhana mode (orders, karigars, buyers, margin, risk, bill) end to end."""

import datetime as dt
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
from app.ledger.engine import LedgerError
from app.main import app
from app.models import Batch, Contractor, CustomerOrder, OrderCost, Payment, VoiceLog, Worker
from app.routers import parchi_link
from app.schemas import ParsedActions, ParsedEvent
from app.seed import reset_demo, seed_karkhana_demo
from app.services import karkhana_view as kv
from app.services.compose import Draft, PendingEvent
from app.services.events import apply_many
from app.services.karkhana_compose import resolve
from app.services.ledger_view import load_ledgers
from app.services.ratelimit import RateLimiter
from tests.auth_helpers import new_worker

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
T = get_strings("en")
TODAY = clock.today()
FIXTURES = Path(__file__).parent / "fixtures" / "extract_karkhana"


def ev(kind: str, **fields: object) -> ParsedEvent:
    return ParsedEvent(event_type=kind, **fields)  # type: ignore[arg-type]


class Scripted:
    """Fake extractor that also records which mode it was asked for."""

    def __init__(self) -> None:
        self.result = ParsedActions()
        self.modes: list[str] = []

    def __call__(self, text: str, names: list[str], items: list[str], mode: str = "karigar"):
        self.modes.append(mode)
        return self.result


@pytest.fixture
def owner(client: TestClient) -> TestClient:
    client.post("/onboarding/demo", data={"who": "karkhana"})
    return client


@pytest.fixture
def voice(owner: TestClient) -> Iterator[Scripted]:
    v = Scripted()
    app.dependency_overrides[get_extractor] = lambda: v
    yield v
    app.dependency_overrides.pop(get_extractor)


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parchi_link, "limiter", RateLimiter(limit=10, window_s=600))


def say(client: TestClient, voice: Scripted, actions: list[ParsedEvent], draft: str = "") -> str:
    voice.result = ParsedActions(actions=actions)
    return client.post("/compose", data={"text": "x", "draft": draft}, headers=HOME).text


def field(html: str, name: str) -> str:
    match = re.search(rf'name="{name}" value="([^"]+)"', html)
    assert match, html
    return match.group(1)


def owner_id(session: Session) -> int:
    worker = session.exec(select(Worker).where(Worker.mode == "karkhana")).one()
    assert worker.id is not None
    return worker.id


# --- The demo story ---


def test_demo_book_matches_her_book_and_shows_risk(session: Session) -> None:
    worker = seed_karkhana_demo(session)
    assert worker.id is not None and seed_karkhana_demo(session).id == worker.id
    ledgers = load_ledgers(session, worker.id)
    dues = {x.contractor.name: d for x in ledgers for k, d in kv.karigar_dues(ledgers).items()
            if k == x.id}  # fmt: skip
    assert dues == {"Sunita ben": D("640.00"), "Farida": D("60.00"), "Meena": D("140.00")}
    home = kv.karkhana_home(ledgers, worker.name, T, TODAY)
    assert (home.lena, home.dena) == (D("1520.00"), D("840.00"))
    assert [(o.buyer, o.risk) for o in home.at_risk] == [("Meera Boutique", "at_risk")]
    margins = {o.buyer: o.margin.profit for o in kv.all_orders(ledgers, TODAY)}
    assert margins == {"Meera Boutique": D("310.00"), "Sapna Sarees": D("750.00")}
    assert kv.estimate(-99, ledgers) is None


def test_screens(owner: TestClient, session: Session) -> None:
    home = owner.get("/").text
    assert "₹1,520" in home and "₹840" in home and T["alerts_title"] in home
    assert T["orders_at_risk"] in owner.get("/alerts").text  # every late order, one tap away
    assert T["nav_orders"] in home and T["nav_earnings"] not in home
    orders = owner.get("/orders").text
    ids = re.findall(r'href="/orders/(\d+)"', orders)
    assert len(ids) == 2 and orders.index("Meera Boutique") < orders.index("Sapna Sarees")
    detail = owner.get(f"/orders/{ids[0]}").text
    assert "₹310" in detail and T["risk_at_risk"] in detail and "Sunita ben" in detail
    assert "₹420" in detail  # still to collect
    karigars = owner.get("/contractors").text
    assert "₹640" in karigars and T["due_out"] in karigars and "Meera Boutique" not in karigars
    buyers = owner.get("/contractors?kind=buyer").text
    assert "₹1,100" in buyers and "Sunita ben" not in buyers
    assert owner.get("/contractors", params={"kind": "buyer", "q": "zzz"}).status_code == 200
    buyer_id = re.findall(r'href="/contractors/(\d+)"', buyers)[0]
    assert "₹1,100" in owner.get(f"/contractors/{buyer_id}").text
    sunita = re.findall(r'href="/contractors/(\d+)"', karigars)[0]
    page = owner.get(f"/contractors/{sunita}").text
    assert T["due_out"] in page and "/share/" not in page  # no worker statement in his book
    assert owner.get("/orders/9999").status_code == 404


def test_bill_pdf_has_scannable_qr(owner: TestClient) -> None:
    order_id = re.findall(r'href="/orders/(\d+)"', owner.get("/orders").text)[0]
    pdf = owner.get(f"/orders/{order_id}/bill.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert b"/Subtype /Image" in pdf.content  # the UPI QR


def test_orders_are_karkhana_only(demo_client: TestClient) -> None:
    assert demo_client.get("/orders").status_code == 404


# --- Voice: the research-plan order dump ---


def test_order_dump_by_voice_one_tap(owner: TestClient, voice: Scripted, session: Session) -> None:
    recorded = json.loads((FIXTURES / "order_dump.json").read_text("utf-8"))["output"]
    voice.result = ParsedActions.model_validate(recorded)
    sheet = owner.post("/compose", data={"text": "x"}, headers=HOME).text
    assert voice.modes == ["karkhana"]
    assert T["stack_title"].format(n=4) in sheet and T["title_order"] in sheet
    assert T["title_paid_in"] in sheet and sheet.count(T["title_given"]) == 2
    # Estimate: 50 x 600 - (30 + 20) x 150 = 22,500, computed by app/ledger/orders.py.
    assert T["label_estimate"] in sheet and "₹22,500" in sheet and "75%" in sheet
    assert sheet.count(T["depends_note"].format(base=1)) == 3

    res = owner.post("/compose/confirm", data={"token": field(sheet, "token"),
                                               "keep": [0, 1, 2, 3]}, headers=HOME)  # fmt: skip
    assert res.status_code == 204
    order = session.exec(select(CustomerOrder).where(CustomerOrder.quantity == 50)).one()
    assert order.sell_rate == D("600.00") and order.due_date > TODAY
    paid = session.exec(select(Payment).where(Payment.order_id == order.id)).one()
    assert paid.amount == D("5000.00")
    given = session.exec(select(Batch).where(Batch.order_id == order.id)).all()
    assert sorted(b.pieces_in for b in given) == [20, 30]
    names = {session.get(Contractor, b.contractor_id).name for b in given}  # type: ignore[union-attr]
    assert names == {"Sunita ben", "Farida"}  # "Sunita" matched her existing row


def test_new_buyer_and_karigar_are_created_with_their_kind(
    owner: TestClient, voice: Scripted, session: Session
) -> None:
    sheet = say(owner, voice, [
        ev("order_created", buyer_name="Kavya Fashions", item="Kurti", pieces=40,
           rate_per_piece=90, due_said="10 din mein"),
        ev("work_given", contractor_name="Rukhsana", pieces=40, rate_per_piece=30,
           order_ref="this"),
    ])  # fmt: skip
    assert sheet.count(T["new_contractor"]) == 2 and "Kurti" in sheet
    owner.post("/compose/confirm", data={"token": field(sheet, "token"), "keep": [0, 1]},
               headers=HOME)  # fmt: skip
    kinds = {c.name: c.kind for c in session.exec(select(Contractor)).all()}
    assert kinds["Kavya Fashions"] == "buyer" and kinds["Rukhsana"] == "karigar"
    order = session.exec(select(CustomerOrder).where(CustomerOrder.item == "Kurti")).one()
    assert order.due_date == TODAY + dt.timedelta(days=10)
    assert session.exec(select(Batch).where(Batch.order_id == order.id)).one().item == "Kurti"


def test_order_questions_one_at_a_time(owner: TestClient, voice: Scripted) -> None:
    ask = say(owner, voice, [ev("order_created", buyer_name="Meera Boutique", item="Kurti",
                                pieces=10)])  # fmt: skip
    assert T["ask_sell_rate"] in ask
    ask = owner.post("/compose/answer", headers=HOME, data={
        "draft": field(ask, "draft"), "field": "rate", "value": "90"}).text  # fmt: skip
    assert T["ask_due"] in ask and T["due_in_7"] in ask
    sheet = owner.post("/compose/answer", headers=HOME, data={
        "draft": field(ask, "draft"), "field": "due",
        "value": (TODAY + dt.timedelta(days=7)).isoformat()}).text  # fmt: skip
    assert T["title_order"] in sheet and "₹90.00" in sheet
    for missing, question in (({"item": "Kurti", "rate_per_piece": 9}, "ask_quantity"),
                              ({"pieces": 5, "rate_per_piece": 9}, "ask_item")):  # fmt: skip
        assert T[question] in say(owner, voice, [ev("order_created", buyer_name="Meera Boutique",
                                                    **missing)])  # fmt: skip
    assert T["ask_buyer"] in say(owner, voice, [ev("order_created", pieces=5)])


def chip_values(html: str) -> list[str]:
    return [json.loads(raw.replace("&#34;", '"'))["value"]
            for raw in re.findall(r"hx-vals='([^']+)'", html)]  # fmt: skip


def test_cost_and_money_in_need_the_right_order(
    owner: TestClient, voice: Scripted, session: Session
) -> None:
    ask = say(owner, voice, [ev("order_cost", amount=800, description="Dhaga")])
    assert T["ask_order"] in ask and "Sapna Sarees" in ask  # never guessed
    sapna = str(session.exec(select(CustomerOrder).where(CustomerOrder.quantity == 300)).one().id)
    assert sapna in chip_values(ask)
    sheet = owner.post("/compose/answer", headers=HOME, data={
        "draft": field(ask, "draft"), "field": "order_id", "value": sapna}).text  # fmt: skip
    assert T["title_cost"] in sheet and "₹800" in sheet and "Dhaga" in sheet
    by_name = say(owner, voice, [ev("order_cost", amount=50, order_ref="Sapna Sarees")])
    assert T["title_cost"] in by_name
    assert T["ask_cost"] in say(owner, voice, [ev("order_cost", order_ref="Sapna Sarees")])
    money = say(owner, voice, [ev("payment_received", buyer_name="Sapna Sarees", amount=500)])
    assert T["title_paid_in"] in money and T["label_paid_in"] in money
    assert T["ask_amount_in"] in say(owner, voice, [ev("payment_received",
                                                       buyer_name="Sapna Sarees")])  # fmt: skip


def test_karigar_work_and_pay(owner: TestClient, voice: Scripted) -> None:
    back = say(owner, voice, [ev("work_returned", contractor_name="Meena", pieces=60,
                                 rejected_pieces=5, material_returned=True)])  # fmt: skip
    assert T["title_returned_by"] in back
    paid = say(owner, voice, [ev("payment", contractor_name="Farida", amount=60)])
    assert T["title_paid_out"] in paid and T["label_paid_out"] in paid
    assert T["ask_karigar"] in say(owner, voice, [ev("work_given", pieces=5, item="Aari",
                                                     rate_per_piece=3)])  # fmt: skip
    assert T["err_not_understood"] in say(owner, voice, [ev("unknown")])


def test_her_book_ignores_karkhana_events(demo_client: TestClient) -> None:
    v = Scripted()
    v.result = ParsedActions(actions=[ev("order_created", buyer_name="X", pieces=5)])
    app.dependency_overrides[get_extractor] = lambda: v
    try:
        html = demo_client.post("/compose", data={"text": "x"}, headers=HOME).text
    finally:
        app.dependency_overrides.pop(get_extractor)
    assert v.modes == ["karigar"]
    assert get_strings("hinglish")["err_not_understood"] in html


def test_prompt_is_mode_aware() -> None:
    assert "KARKHANA" in build_system_prompt(["Sunita"], [], "karkhana")
    assert "KARKHANA" not in build_system_prompt(["Rameshbhai"], [])
    for f in FIXTURES.glob("*.json"):
        ParsedActions.model_validate(json.loads(f.read_text("utf-8"))["output"])


# --- Bill link: buyer agrees and pays, he confirms ---


def test_bill_link_agree_pay_and_confirm(owner: TestClient, session: Session) -> None:
    order_id = re.findall(r'href="/orders/(\d+)"', owner.get("/orders").text)[0]
    sent = owner.post(f"/orders/{order_id}/send", data={"lang": "en"}, follow_redirects=False)
    text = unquote(sent.headers["location"])
    assert "Meera Boutique" in text and "Balance ₹420" in text
    pid = re.search(r"/p/([A-Za-z0-9_-]+)", text).group(1)  # type: ignore[union-attr]
    page = owner.get(f"/p/{pid}").text
    assert T["bill_from"].format(seller="Ramesh Embroidery Works") in page
    assert "am=420.00" in page and T["bill_not_tax"] in page
    owner.post(f"/p/{pid}/respond", data={"answer": "agreed"})
    assert "Meera Boutique agreed" in owner.get(f"/orders/{order_id}").text
    owner.post(f"/p/{pid}/paid", data={"utr": "998877"})
    home = owner.get("/").text
    claim = re.search(r'hx-post="/claims/(\d+)/review"', home)
    assert claim and "₹420" in home
    sheet = owner.post(f"/claims/{claim.group(1)}/review", headers=HOME).text
    assert T["title_paid_in"] in sheet
    owner.post("/compose/confirm", data={"token": field(sheet, "token")}, headers=HOME)
    paid = session.exec(select(Payment).where(Payment.order_id == int(order_id),
                                              Payment.amount == D("420.00"))).one()  # fmt: skip
    assert paid.contractor_id == session.get(CustomerOrder, int(order_id)).buyer_id  # type: ignore[union-attr]
    assert "upi://" not in owner.get(f"/p/{pid}").text  # balance now zero


# --- Onboarding, settings, reset ---


def test_onboarding_and_settings_mode(client: TestClient, session: Session) -> None:
    page = client.get("/onboarding").text
    assert T["try_demo_karkhana"] in page or get_strings("hinglish")["try_demo_karkhana"] in page
    new_worker(client, "Imran", "en", "karkhana")
    assert T["nav_orders"] in client.get("/").text
    client.post("/settings/mode", data={"mode": "karigar", "business_name": " Imran  Works "})
    worker = session.exec(select(Worker).where(Worker.name == "Imran")).one()
    session.refresh(worker)
    assert (worker.mode, worker.business_name) == ("karigar", "Imran Works")
    client.post("/settings/mode", data={"mode": "boss"})
    session.refresh(worker)
    assert worker.mode == "karigar"


def test_reset_karkhana_demo(owner: TestClient, session: Session) -> None:
    before = owner_id(session)
    owner.post("/settings/reset-demo")
    session.expire_all()
    assert owner_id(session) != before
    assert len(session.exec(select(CustomerOrder)).all()) == 2
    assert len(session.exec(select(OrderCost)).all()) == 2
    assert reset_demo(session, mode="karkhana").mode == "karkhana"


# --- Edges: never guess an order, guards on save ---


def test_unclear_order_links_ask_and_cost_saves(
    owner: TestClient, voice: Scripted, session: Session
) -> None:
    given = say(owner, voice, [ev("work_given", contractor_name="Meena", item="Zari border",
                                  pieces=5, rate_per_piece=4, order_ref="Nobody")])  # fmt: skip
    assert T["ask_order"] in given
    assert T["ask_buyer"] in say(owner, voice, [ev("payment_received", amount=5)])
    money = say(owner, voice, [ev("payment_received", buyer_name="Sapna Sarees", amount=5,
                                  order_ref="Nobody")])  # fmt: skip
    assert T["ask_order"] in money
    sheet = say(owner, voice, [ev("order_cost", amount=800, description="Dhaga",
                                  order_ref="Sapna Sarees")])  # fmt: skip
    owner.post("/compose/confirm", data={"token": field(sheet, "token")}, headers=HOME)
    assert session.exec(select(OrderCost).where(OrderCost.amount == D("800.00"))).one()


def test_cost_without_open_orders_is_a_notice(
    owner: TestClient, voice: Scripted, session: Session
) -> None:
    for o in session.exec(select(CustomerOrder)).all():
        o.closed_at = TODAY
        session.add(o)
    session.commit()
    assert T["err_no_orders"] in say(owner, voice, [ev("order_cost", amount=10)])


def test_save_guards_for_orders(session: Session) -> None:
    worker = seed_karkhana_demo(session)
    assert worker.id is not None
    log = VoiceLog(worker_id=worker.id, raw_text="x")
    session.add(log)
    session.commit()
    assert log.id is not None
    buyer = session.exec(select(Contractor).where(Contractor.name == "Meera Boutique")).one()
    other = Worker(name="Other karkhana", mode="karkhana")
    session.add(other)
    session.commit()
    stranger = CustomerOrder(worker_id=other.id or 0, buyer_id=buyer.id or 0, item="X", quantity=1,
                             sell_rate=D("1"), due_date=TODAY, created_at=TODAY)  # fmt: skip
    session.add(stranger)
    session.commit()
    foreign = PendingEvent(kind="payment", log_id=log.id, contractor_id=buyer.id, amount=D("5"),
                           order_id=stranger.id)  # fmt: skip
    incomplete = PendingEvent(kind="order_created", log_id=log.id, contractor_id=buyer.id)
    for bad in (foreign, incomplete):
        with pytest.raises(LedgerError):
            apply_many(session, worker.id, log.id, [(bad, True)], TODAY)
        session.rollback()
    ledgers = load_ledgers(session, worker.id)
    unknown = Draft(text="x", event=ev("unknown"), log_id=log.id, mode="karkhana")
    assert resolve(unknown, ledgers, T).text == T["err_not_understood"]  # type: ignore[union-attr]


def test_bill_without_upi_has_no_qr(owner: TestClient, session: Session) -> None:
    owner.post("/settings/upi", data={"upi_id": ""})
    order_id = re.findall(r'href="/orders/(\d+)"', owner.get("/orders").text)[0]
    pdf = owner.get(f"/orders/{order_id}/bill.pdf").content
    assert pdf.startswith(b"%PDF") and b"/Subtype /Image" not in pdf


def test_recorded_karkhana_outputs_mean_what_he_said() -> None:
    def actions(name: str) -> list[ParsedEvent]:
        data = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))["output"]
        return ParsedActions.model_validate(data).actions

    dump = actions("order_dump")
    assert [a.event_type for a in dump] == [
        "order_created", "payment_received", "work_given", "work_given"
    ]  # fmt: skip
    assert (dump[0].pieces, dump[0].rate_per_piece, dump[1].amount) == (50, 600, 5000)
    assert all(a.order_ref == "this" for a in dump[1:])
    cost, back = actions("cost_and_return")
    assert (cost.amount, cost.order_ref, back.pieces, back.rejected_pieces) == (
        800, "Sapna Sarees", 60, 5
    )  # fmt: skip
    paid, received = actions("pay_karigar_en")
    assert (paid.event_type, paid.amount) == ("payment", 500)
    assert (received.event_type, received.amount) == ("payment_received", 2000)

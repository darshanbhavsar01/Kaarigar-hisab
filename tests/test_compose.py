"""End-to-end compose flow with a fake extractor: say -> ask/confirm -> save."""

import json
import re
from collections.abc import Iterator
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.ai.extract import ExtractionFailed, get_extractor
from app.db import get_engine
from app.main import app
from app.models import Batch, Contractor, Payment, Rejection, ReturnEntry, VoiceLog
from app.schemas import ParsedEvent

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}


class Voice:
    """Scripted LLM: maps a sentence to the ParsedEvent the model would return."""

    def __init__(self) -> None:
        self.script: dict[str, ParsedEvent] = {}
        self.heard: list[str] = []

    def __call__(self, text: str, contractors: list[str], items: list[str]) -> ParsedEvent:
        self.heard.append(text)
        if text not in self.script:
            raise ExtractionFailed
        return self.script[text]


@pytest.fixture
def voice(demo_client: TestClient) -> Iterator[Voice]:
    v = Voice()
    app.dependency_overrides[get_extractor] = lambda: v
    yield v
    app.dependency_overrides.pop(get_extractor)


def say(client: TestClient, voice: Voice, text: str, draft: str = "", **event) -> str:
    if event:
        voice.script[text] = ParsedEvent(**event)
    return client.post("/compose", data={"text": text, "draft": draft}, headers=HOME).text


def token(html: str, name: str = "token") -> str:
    match = re.search(rf'name="{name}" value="([^"]+)"', html)
    assert match, html
    return match.group(1)


def chips(html: str) -> list[dict]:
    return [json.loads(raw.replace("&#34;", '"')) for raw in re.findall(r"hx-vals='([^']+)'", html)]


def tap(client: TestClient, chip: dict) -> str:
    return client.post("/compose/answer", data=chip, headers=HOME).text


def confirm(client: TestClient, html: str, **extra: str):
    return client.post("/compose/confirm", data={"token": token(html), **extra}, headers=HOME)


def rows(model):
    with Session(get_engine()) as s:
        return s.exec(select(model)).all()


# --- Material received ---


def test_received_asks_item_then_confirms_and_saves(demo_client, voice) -> None:
    html = say(demo_client, voice, "Rameshbhai pase thi 200 piece lidha, 3 rupiya bhaav",
               event_type="material_received", contractor_name="Rameshbhai", pieces=200,
               rate_per_piece=3.0)  # fmt: skip
    assert "Kaunsa kaam?" in html
    assert [c["value"] for c in chips(html)] == ["Aari embroidery", "Zari border"]
    sheet = tap(demo_client, chips(html)[0])
    assert "Maal liya" in sheet and "₹3.00" in sheet and "200" in sheet
    assert "Haan, sahi hai" in sheet and "Pichhla bhaav" not in sheet
    response = confirm(demo_client, sheet)
    assert response.status_code == 204
    assert response.headers["HX-Redirect"] == "/?saved=1"
    newest = max(rows(Batch), key=lambda b: b.id)
    assert (newest.item, newest.pieces_in, newest.rate_per_piece) == (
        "Aari embroidery",
        200,
        D("3.00"),
    )
    assert rows(VoiceLog)[-1].confirmed is True
    assert "Save ho gaya" in demo_client.get("/?saved=1").text


def test_missing_rate_prefills_last_rate_as_suggested(demo_client, voice) -> None:
    sheet = say(demo_client, voice, "Rameshbhai se 100 piece aari embroidery liye",
                event_type="material_received", contractor_name="Rameshbhai", pieces=100,
                item="aari embroidery")  # fmt: skip
    assert "₹2.50" in sheet and "Pichhla bhaav" in sheet


def test_lower_rate_shows_rate_cut_on_sheet(demo_client, voice) -> None:
    sheet = say(
        demo_client,
        voice,
        "x",
        event_type="material_received",
        contractor_name="Ramesh bhai",
        pieces=50,
        item="Aari",
        rate_per_piece=2.0,
    )
    assert "bhaav ₹2.50 se ₹2.00 ho gaya" in sheet


def test_missing_rate_for_new_item_asks_with_rate_chips(demo_client, voice) -> None:
    html = say(demo_client, voice, "x", event_type="material_received",
               contractor_name="Rameshbhai", pieces=50, item="kite")  # fmt: skip
    assert "Bhaav kitna hai?" in html
    assert [c["value"] for c in chips(html)] == ["2.50", "3.00", "4.00"]
    sheet = tap(demo_client, chips(html)[1])
    assert "Kite" in sheet and "₹3.00" in sheet


def test_missing_pieces_typed_answer_is_merged_with_sentence(demo_client, voice) -> None:
    html = say(
        demo_client,
        voice,
        "Sethji pase thi agarbatti lidhi",
        event_type="material_received",
        contractor_name="Sethji",
        item="agarbatti",
        rate_per_piece=0.5,
    )
    assert "Kitne piece?" in html
    merged = "Sethji pase thi agarbatti lidhi. 300"
    sheet = say(demo_client, voice, "300", draft=token(html, "draft"))
    assert voice.heard[-1] == merged  # not scripted yet: extraction "failed"
    assert "Sun nahi paaye" in sheet
    voice.script[merged] = ParsedEvent(
        event_type="material_received",
        contractor_name="Sethji",
        item="agarbatti",
        rate_per_piece=0.5,
        pieces=300,
    )
    sheet = say(demo_client, voice, "300", draft=token(html, "draft"))
    assert "300" in sheet and "₹0.50" in sheet and "Agarbatti" in sheet


def test_new_contractor_is_created_on_confirm(demo_client, voice) -> None:
    sheet = say(demo_client, voice, "x", event_type="material_received", contractor_name="Kantaben",
                pieces=40, item="papad", rate_per_piece=1.5)  # fmt: skip
    assert "Naya seth" in sheet
    confirm(demo_client, sheet)
    assert "Kantaben" in [c.name for c in rows(Contractor)]


def test_no_contractor_asks_with_all_contractors(demo_client, voice) -> None:
    html = say(demo_client, voice, "x", event_type="material_received", pieces=10, item="papad",
               rate_per_piece=1.0)  # fmt: skip
    assert "Kaunse seth?" in html
    assert [c["value"] for c in chips(html)] == ["1", "2"]


def test_ambiguous_name_asks_which_one(demo_client, voice) -> None:
    say(demo_client, voice, "x", event_type="material_received", contractor_name="Ramesh Patel",
        pieces=10, item="papad", rate_per_piece=1.0)  # fmt: skip
    confirm(demo_client, say(demo_client, voice, "x"))
    html = say(demo_client, voice, "y", event_type="payment", contractor_name="Ramesh", amount=50)
    assert "Kaunse seth ki baat hai?" in html
    labels = re.findall(r"font-semibold hover:border-brand\">\s*([^<]+?)\s*</button>", html)
    assert labels == ["Rameshbhai", "Ramesh Patel"]
    sheet = tap(demo_client, chips(html)[1])
    assert "Ramesh Patel" in sheet and "₹50" in sheet


# --- Work returned / rejected ---


def test_demo_messy_return_goes_to_new_batch_and_flags_red(demo_client, voice) -> None:
    confirm(demo_client, say(demo_client, voice, "new", event_type="material_received",
                             contractor_name="Rameshbhai", pieces=200, item="Aari embroidery",
                             rate_per_piece=3.0))  # fmt: skip
    sheet = say(demo_client, voice, "200... nahi 180 wapas diye, 20 reject, maal wapas nahi diya",
                event_type="work_returned", pieces=180, rejected_pieces=20,
                material_returned=False)  # fmt: skip
    assert "Kaam wapas diya" in sheet and "Rameshbhai" in sheet
    assert "(200 baaki)" in sheet  # the new batch, not the old one with 20 left
    assert "maal wapas nahi mila" in sheet
    assert "20 reject piece ka maal wapas nahi mila" in sheet
    assert "batch mein 10% reject hua" in sheet
    confirm(demo_client, sheet)
    assert rows(ReturnEntry)[-1].pieces_returned == 180
    assert (rows(Rejection)[-1].pieces, rows(Rejection)[-1].material_returned) == (20, False)


def test_rejection_without_material_status_asks_yes_no(demo_client, voice) -> None:
    html = say(
        demo_client, voice, "x", event_type="rejected", contractor_name="Rameshbhai", pieces=5
    )
    assert "Reject maal wapas mila?" in html
    sheet = tap(demo_client, chips(html)[0])
    assert "Reject hua" in sheet and "maal wapas mila" in sheet
    assert "maal wapas nahi mila" not in sheet


def test_return_without_pieces_offers_pending_chip(demo_client, voice) -> None:
    html = say(demo_client, voice, "x", event_type="work_returned", contractor_name="Rameshbhai")
    assert "Kitne piece wapas diye?" in html
    assert chips(html)[0]["value"] == "20"
    sheet = tap(demo_client, chips(html)[0])
    assert "(20 baaki)" in sheet


def test_too_many_pieces_is_a_notice(demo_client, voice) -> None:
    html = say(demo_client, voice, "x", event_type="work_returned", pieces=21)
    assert "Aari embroidery ke sirf 20 piece baaki hain" in html


def test_contractor_with_nothing_open(demo_client, voice) -> None:
    html = say(
        demo_client, voice, "x", event_type="work_returned", contractor_name="Sethji", pieces=5
    )
    assert "Sethji ka koi kaam baaki nahi hai" in html


def test_unknown_contractor_for_work_asks_from_open_ones(demo_client, voice) -> None:
    html = say(
        demo_client, voice, "x", event_type="work_returned", contractor_name="Mahesh", pieces=5
    )
    assert "Mahesh naam ke seth nahi mile" in html
    assert [c["value"] for c in chips(html)] == ["1"]


def test_saving_twice_or_after_batch_filled_is_safe(demo_client, voice) -> None:
    before = len(rows(ReturnEntry))
    first = say(demo_client, voice, "a", event_type="work_returned", pieces=20)
    second = say(demo_client, voice, "b", event_type="work_returned", pieces=20)
    assert confirm(demo_client, first).status_code == 204
    assert confirm(demo_client, first).status_code == 204  # double tap: no second row
    assert len(rows(ReturnEntry)) == before + 1
    # The same entry again the same day is refused unless she says it is new...
    assert "pehle se save hai" in confirm(demo_client, second).text
    # ...and even then the batch guard holds (that batch has nothing left): nothing saved.
    assert "Save nahi hua" in confirm(demo_client, second, again="0").text
    assert len(rows(ReturnEntry)) == before + 1


# --- Payments ---


def test_payment_with_unagreed_deduction(demo_client, voice) -> None:
    sheet = say(demo_client, voice, "Sethji ne 400 rupiya diye, 100 advance kaata",
                event_type="payment", contractor_name="Rameshbhai", amount=400.0,
                deduction_amount=100.0, deduction_reason="advance")  # fmt: skip
    assert "Paisa mila" in sheet and "₹400" in sheet and "₹100" in sheet
    assert "Yeh kataui manzoor hai?" in sheet
    confirm(demo_client, sheet)  # checkbox unticked: not agreed
    payment = rows(Payment)[-1]
    assert (payment.amount, payment.deduction_amount, payment.deduction_agreed) == (
        D("400.00"), D("100.00"), False,
    )  # fmt: skip
    assert "₹240" in demo_client.get("/").text  # 640 - 400; disputed 100 not subtracted


def test_payment_with_agreed_deduction_reduces_due(demo_client, voice) -> None:
    sheet = say(demo_client, voice, "x", event_type="payment", contractor_name="Rameshbhai",
                amount=400.0, deduction_amount=100.0)  # fmt: skip
    confirm(demo_client, sheet, deduction_agreed="yes")
    assert "₹140" in demo_client.get("/").text


def test_payment_without_amount_offers_due_chip(demo_client, voice) -> None:
    html = say(demo_client, voice, "x", event_type="payment", contractor_name="Rameshbhai")
    assert "Kitne rupaye mile?" in html
    assert chips(html)[0]["value"] == "640.00"
    assert "₹640" in tap(demo_client, chips(html)[0])


# --- Everything else ---


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"event_type": "unknown"}, "Samajh nahi aaya"),
        ({"event_type": "query", "query_type": "due"}, "Kul baaki"),
    ],
)
def test_unknown_and_query_give_notices(demo_client, voice, event, expected) -> None:
    assert expected in say(demo_client, voice, "x", **event)


def test_ai_failure_says_dobara_and_is_logged(demo_client, voice) -> None:
    assert "Dobara boliye" in say(demo_client, voice, "not scripted")
    log = rows(VoiceLog)[-1]
    assert (log.raw_text, log.parsed_json, log.confirmed) == ("not scripted", None, False)


def test_empty_text(demo_client, voice) -> None:
    assert "Ek baat boliye" in say(demo_client, voice, "   ")


def test_every_parse_is_logged(demo_client, voice) -> None:
    say(demo_client, voice, "Sethji ne 50 diye", event_type="payment", contractor_name="Sethji",
        amount=50.0)  # fmt: skip
    log = rows(VoiceLog)[-1]
    assert log.raw_text == "Sethji ne 50 diye" and log.event_type == "payment"
    assert json.loads(log.parsed_json)["actions"][0]["amount"] == 50.0


def test_tampered_tokens_are_rejected(demo_client, voice) -> None:
    bad = demo_client.post("/compose/confirm", data={"token": "forged"}, headers=HOME)
    assert "Der ho gayi" in bad.text
    answer = {"draft": "forged", "field": "pieces", "value": "5"}
    assert "Der ho gayi" in tap(demo_client, answer)


@pytest.mark.parametrize(
    ("field", "value"),
    [("pieces", "-3"), ("pieces", "abc"), ("rate", "0"), ("amount", "x"), ("hack", "1")],
)
def test_invalid_chip_answers_are_400(demo_client, voice, field, value) -> None:
    html = say(demo_client, voice, "x", event_type="payment", contractor_name="Rameshbhai")
    response = demo_client.post(
        "/compose/answer", data={"draft": token(html, "draft"), "field": field, "value": value}
    )
    assert response.status_code == 400


def test_redirect_after_save_stays_on_same_site(demo_client, voice) -> None:
    sheet = say(demo_client, voice, "x", event_type="payment", contractor_name="Sethji", amount=5.0)
    response = demo_client.post(
        "/compose/confirm", data={"token": token(sheet)},
        headers={"HX-Request": "true", "HX-Current-URL": "http://evil.example//evil.example/x"},
    )  # fmt: skip
    assert response.headers["HX-Redirect"] == "/?saved=1"
    sheet = say(demo_client, voice, "y", event_type="payment", contractor_name="Sethji", amount=6.0)
    response = demo_client.post(
        "/compose/confirm", data={"token": token(sheet)},
        headers={"HX-Current-URL": "http://testserver/contractors/2"},
    )  # fmt: skip
    assert response.headers["HX-Redirect"] == "/contractors/2?saved=1"


def test_nothing_open_for_new_worker(client: TestClient) -> None:
    voice = Voice()
    app.dependency_overrides[get_extractor] = lambda: voice
    try:
        client.post("/onboarding", data={"lang": "hinglish", "name": "Asha"})
        html = say(client, voice, "x", event_type="work_returned", pieces=5)
        assert "Kisi seth ka kaam baaki nahi hai" in html
    finally:
        app.dependency_overrides.pop(get_extractor)

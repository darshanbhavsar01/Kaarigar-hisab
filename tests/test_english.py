"""English is a full product language: onboarding, speech, statements, PDF, extraction."""

import datetime as dt
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.i18n import LANGUAGES, get_strings, speech_lang
from app.i18n.numbers import speak_inr, words_en_in
from app.seed import seed_demo
from app.services import speech
from app.services.ledger_view import load_ledgers
from app.services.statements import build_private_note, build_statement
from tests.auth_helpers import login

TODAY = dt.date(2026, 12, 13)


@pytest.mark.parametrize(
    ("n", "text"),
    [
        (0, "zero"),
        (7, "seven"),
        (15, "fifteen"),
        (40, "forty"),
        (99, "ninety-nine"),
        (100, "one hundred"),
        (640, "six hundred forty"),
        (1000, "one thousand"),
        (18000, "eighteen thousand"),
        (100000, "one lakh"),
        (123456, "one lakh twenty-three thousand four hundred fifty-six"),
        (10000000, "one crore"),
        (2500000005, "two hundred fifty crore five"),
    ],
)
def test_words_en_in(n: int, text: str) -> None:
    assert words_en_in(n) == text


def test_english_money_is_spoken_in_words() -> None:
    ts = get_strings("en")
    assert speech.money(D("640"), ts) == "six hundred forty rupees"
    assert speech.money(D("2.50"), ts) == "two rupees fifty paise"
    assert speech.total_due(D("123456"), ts).startswith("Total due is one lakh twenty-three")
    # Other languages keep digits, which their voices read correctly.
    assert speak_inr(D("640"), "{r} रुपये", "{r} रुपये {p} पैसे") == "640 रुपये"


def test_english_is_a_language_choice_and_speaks_english() -> None:
    assert ("en", "English") in LANGUAGES
    assert speech_lang("en") == "en"
    assert get_strings("en")["_lang"] == "en"


def test_onboarding_has_four_cards_and_creates_english_worker(client: TestClient) -> None:
    html = client.get("/onboarding").text
    for native in ("ગુજરાતી", "हिंदी", "Hinglish", "English"):
        assert native in html
    assert "Choose your language" in html
    login(client, lang="en")
    assert "What is your name?" in client.get("/onboarding/name?lang=en").text
    home = client.post("/onboarding", data={"lang": "en", "name": "Asha"}).text
    assert 'lang="en"' in home and "Asha" in home


def test_settings_switch_to_english(demo_client: TestClient) -> None:
    demo_client.post("/settings/language", data={"lang": "en"})
    html = demo_client.get("/").text
    assert 'lang="en"' in html and "Listen" in html and "₹640" in html


def test_english_statement_and_note(session: Session) -> None:
    worker = seed_demo(session, today=TODAY)
    assert worker.id is not None
    ramesh = load_ledgers(session, worker.id)[0]
    text = build_statement(ramesh, "Sunita ben", "en", "sunita@okbank")
    assert text.startswith("Namaste Rameshbhai,")
    assert "Balance due: ₹640" in text and "Pay by UPI: sunita@okbank" in text
    note = build_private_note(ramesh, "Sunita ben", "en")
    assert "Rameshbhai" in note and "₹640" in note


def test_english_pramaan_pdf(demo_client: TestClient) -> None:
    demo_client.post("/settings/language", data={"lang": "en"})
    pdf = demo_client.get("/earnings/pramaan.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

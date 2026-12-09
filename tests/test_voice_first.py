"""Voice-first worker screens: mic-first Home, Listening hint, the one-question Ask
screen, the confirm preview, the Sheth screen in counts, names in her script."""

import re
from collections.abc import Iterator
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.ai.prompts import build_system_prompt
from app.i18n import en, get_strings, gu, hi, hinglish
from app.i18n.number_words import parse_spoken_number
from app.main import app
from app.models import Batch, Contractor, Payment, ReturnEntry, Worker
from app.services import compose, ledger_view, names
from tests.auth_helpers import login
from tests.test_compose import HOME, Voice, say, token

pytestmark = pytest.mark.usefixtures("demo_client")


@pytest.fixture
def voice(demo_client: TestClient) -> Iterator[Voice]:
    from app.ai.extract import get_extractor

    v = Voice()
    app.dependency_overrides[get_extractor] = lambda: v
    yield v
    app.dependency_overrides.pop(get_extractor)


def reply(client: TestClient, html: str, pad: str = "", said: str = "") -> str:
    data = {"draft": token(html, "draft"), "pad": pad, "said": said}
    return client.post("/compose/reply", data=data, headers=HOME).text


def demo_worker(session: Session) -> Worker:
    return session.exec(select(Worker).where(Worker.is_demo, Worker.mode == "karigar")).one()


def her_ramesh(session: Session) -> Contractor:
    worker = demo_worker(session)
    query = select(Contractor).where(Contractor.worker_id == worker.id,
                                     Contractor.name == "Rameshbhai")  # fmt: skip
    return session.exec(query).one()


# --- Home: mic first, Enter sends, alerts above the fold, three tabs ---


def test_home_order_mic_and_three_tabs(demo_client: TestClient) -> None:
    html = demo_client.get("/").text
    order = ['id="munim"', 'id="home-summary"', "reject piece ka maal nahi mila", "bhaav ghata",
             'id="recent-title"']  # fmt: skip
    positions = [html.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert "Dabakar boliye" in html and "Likhna hai?" in html and "Wispr Flow" in html
    for picture in ("Maal liya", "Kaam diya", "Paise mile", "Reject"):
        assert picture in html
    assert "open('payment')" in html  # a tile opens Listening with its event as the hint
    # Khata photo, reminders and parchi moved to "More", below the recent entries.
    assert html.index('href="/khata"') > html.index('id="recent-title"')
    nav = html.split('aria-label="Main"')[1]
    assert 'href="/settings"' not in nav and "grid-cols-3" in nav
    assert 'href="/settings"' in html.split('id="munim"')[0]  # the gear by her name


def test_enter_sends_and_shift_enter_is_a_new_line(demo_client: TestClient) -> None:
    html = demo_client.get("/").text
    handler = (
        "if (!$event.shiftKey && !$event.isComposing) "
        "{ $event.preventDefault(); $el.form.requestSubmit() }"
    )
    for box in ('id="composer-text"', 'id="listen-text"'):
        tag = html.split(box)[1].split(">")[0]
        assert handler in tag


def test_listening_screen_has_examples_and_no_fake_recording(demo_client: TestClient) -> None:
    html = demo_client.get("/").text
    listen = html.split('aria-labelledby="listen-title"')[1]
    assert "Sun rahe hain…" in listen and "Wispr Flow · Hinglish" in listen
    assert "Rameshbhai ko 60 piece wapas diye" in listen and "Seth ne 300 rupaye diye" in listen
    assert "Bol liya? Yahan dabaiye" in listen
    assert 'x-show="live && focused"' in listen  # waveform only while text arrives
    assert "Keyboard par Wispr Flow ka button dabaiye" in listen


def test_no_sound_before_her_first_tap(demo_client: TestClient) -> None:
    """On page load nothing calls play(); the munim waits for a pointerup."""
    html = demo_client.get("/").text
    assert "$nextTick(() => $el.click())" not in html
    assert html.count("addEventListener('pointerup'") == 1


# --- Listening hint reaches the extractor, and only as a hint ---


class HintedVoice(Voice):
    def __init__(self) -> None:
        super().__init__()
        self.hints: list[str | None] = []

    def __call__(self, text, contractors, items, hint=None):  # type: ignore[override]
        self.hints.append(hint)
        return super().__call__(text, contractors, items)


@pytest.fixture
def hinted() -> Iterator[HintedVoice]:
    from app.ai.extract import get_extractor

    v = HintedVoice()
    app.dependency_overrides[get_extractor] = lambda: v
    yield v
    app.dependency_overrides.pop(get_extractor)


def test_tile_hint_is_passed_and_junk_hints_are_dropped(demo_client, hinted) -> None:
    from app.schemas import ParsedEvent

    hinted.script["paise"] = ParsedEvent(event_type="payment", contractor_name="Rameshbhai",
                                         amount=100.0)  # fmt: skip
    for hint in ("payment", "launch_rocket", ""):
        demo_client.post("/compose", data={"text": "paise", "hint": hint}, headers=HOME)
    assert hinted.hints == ["payment", None, None]


def test_prompt_mentions_the_hint_but_words_win() -> None:
    prompt = build_system_prompt(["Rameshbhai"], [], hint="payment")
    assert "She tapped the picture for payment" in prompt and "follow her words" in prompt
    assert "tapped the picture" not in build_system_prompt([], [], hint="nonsense")


# --- Ask screen: one question, number read in Python ---


def test_missing_count_asks_once_and_reads_the_pad(demo_client, voice, session) -> None:
    html = say(demo_client, voice, "Ramesh ko wapas diye", event_type="work_returned",
               contractor_name="Rameshbhai")  # fmt: skip
    assert "Kitne piece wapas diye?" in html and "Boliye, ya number dabaiye" in html
    assert 'name="pad"' in html and "Ramesh ko wapas diye" in html  # "Aapne kaha"
    sheet = reply(demo_client, html, pad="10")
    assert "Haan, sahi hai" in sheet and "piece wapas" in sheet
    assert not session.exec(select(ReturnEntry).where(ReturnEntry.pieces_returned == 10)).all()


def test_missing_amount_reads_spoken_words(demo_client, voice) -> None:
    html = say(demo_client, voice, "Ramesh ne paise diye", event_type="payment",
               contractor_name="Rameshbhai")  # fmt: skip
    assert "Kitne rupaye mile?" in html
    sheet = reply(demo_client, html, said="paanch sau rupaye")
    assert "₹500" in sheet and "Haan, sahi hai" in sheet
    assert voice.heard == ["Ramesh ne paise diye"]  # the answer never went to the AI


@pytest.mark.parametrize("said", ["pata nahi", "60 ya 70", ""])
def test_unclear_answer_asks_the_same_question_again(demo_client, voice, said) -> None:
    html = say(demo_client, voice, "x", event_type="payment", contractor_name="Rameshbhai")
    again = reply(demo_client, html, said=said)
    assert "Kitne rupaye mile?" in again and "Samajh nahi aaya. Number phir se boliye." in again
    assert "Haan, sahi hai" not in again


def test_two_missing_values_are_asked_one_after_the_other(demo_client, voice) -> None:
    html = say(demo_client, voice, "x", event_type="material_received",
               contractor_name="Rameshbhai", item="Papad")  # fmt: skip
    first = re.search(r'id="ask-question"[^>]*>([^<]+)<', html)
    assert first and "Kitne piece" in first.group(1)
    second = reply(demo_client, html, pad="100")
    question = re.search(r'id="ask-question"[^>]*>([^<]+)<', second)
    assert question and question.group(1) != first.group(1)
    assert "Haan, sahi hai" in reply(demo_client, second, pad="2.50")


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("60", "60"), ("૬૦ પીસ", "60"), ("६० पीस", "60"), ("saath", "60"), ("साठ", "60"),
        ("સાઠ", "60"), ("do sau pachas", "250"), ("₹1,200", "1200"), ("2.50 rupaye", "2.50"),
        ("ek hazaar do sau", "1200"), ("पाँच सौ", "500"), ("60 aur 70", None), ("kuch", None),
        ("", None),
    ],
)  # fmt: skip
def test_spoken_numbers(text: str, number: str | None) -> None:
    assert parse_spoken_number(text) == number


# --- Confirm sheet: read-back, ledger preview, "say it again" saves nothing ---


def test_confirm_shows_ledger_preview_before_after(demo_client, voice, session) -> None:
    sheet = say(demo_client, voice, "10 wapas", event_type="work_returned",
                contractor_name="Rameshbhai", pieces=10)  # fmt: skip
    # Aari batch of 100 has 20 at home: the ledger says 20 -> 10 after this return.
    assert "Ghar par baaki piece" in sheet
    assert re.search(r'20 <span class="text-text-muted">→</span> 10', sheet)
    assert "Aap “Haan” kahengi tabhi save hoga" in sheet
    assert "Nahi, phir se boliye" in sheet and "$dispatch('listen', 'work_returned')" in sheet
    assert "Haath se badlo" in sheet
    # Showing the sheet (and closing it with "Nahi") writes nothing.
    assert not session.exec(select(ReturnEntry).where(ReturnEntry.pieces_returned == 10)).all()


def test_confirm_payment_preview_is_the_due(demo_client, voice) -> None:
    sheet = say(demo_client, voice, "500 mile", event_type="payment",
                contractor_name="Rameshbhai", amount=500.0)  # fmt: skip
    assert "Baaki paise" in sheet
    assert re.search(r'₹640 <span class="text-text-muted">→</span> ₹140', sheet)


# --- Sheth screen: counts and bars from the ledger, no percentages ---


def test_sheth_batches_in_counts(demo_client, session) -> None:
    worker, ramesh = demo_worker(session), her_ramesh(session)
    t = get_strings("hinglish")
    d = ledger_view.contractor_detail(session, worker.id or 0, ramesh.id or 0, t)
    assert d is not None
    rows = {(b.item, b.pieces_in): b for b in d.batches}
    first, latest, zari = (
        rows[("Aari embroidery", 200)],
        rows[("Aari embroidery", 100)],
        rows[("Zari border", 150)],
    )
    assert (first.returned, first.rejected, first.pending, first.material_out) == (180, 20, 0, 20)
    assert first.bar == (90, 10, 0)
    assert (latest.returned, latest.pending, latest.bar) == (80, 20, (80, 0, 20))
    assert latest.rate_cut == (D("3.00"), D("2.50"))
    assert zari.settled and not first.settled and not latest.settled
    html = demo_client.get(f"/contractors/{ramesh.id}").text
    for text in ("180 paas", "20 reject", "20 ghar par", "₹640 dene baaki",
                 "Seth ko hisaab bhejiye (WhatsApp)"):  # fmt: skip
        assert text in html
    batches = html.split('id="batches-title"')[1].split('id="payments-title"')[0]
    assert "%" not in re.sub(r"<[^>]+>", " ", batches)  # what she sees (bar widths are CSS)


def test_contractor_list_shows_reject_count_not_percent(demo_client) -> None:
    html = demo_client.get("/contractors").text
    rejected = html.split("Reject</dt>")[1].split("</dd>")[0]
    assert rejected.strip().endswith(">20") and "4.7%" not in html


# --- Names in her script ---


def test_display_name_falls_back_to_stored_name() -> None:
    c = Contractor(id=1, worker_id=1, name="Rameshbhai", display_name_gu="રમેશભાઈ")
    assert names.contractor_name(c, "gu") == "રમેશભાઈ"
    assert names.contractor_name(c, "hi") == "Rameshbhai"  # no Devanagari name stored
    assert names.contractor_name(c, "hinglish") == "Rameshbhai"
    assert names.contractor_name(c, "en") == "Rameshbhai"
    assert names.item_name("Aari  Embroidery", "gu") == "આરી ભરત"
    assert names.item_name("Zari border", "hi") == "ज़री बॉर्डर"
    assert names.item_name("Silk saree", "gu") == "Silk saree"
    assert names.item_name("Agarbatti", "en") == "Agarbatti"


def test_gujarati_book_shows_names_in_her_script(demo_client, session) -> None:
    demo_client.post("/settings/language", data={"lang": "gu"})
    home = demo_client.get("/").text
    assert "નમસ્તે, સુનીતા બેન" in home and "રમેશભાઈ" in home
    ramesh = her_ramesh(session)
    detail = demo_client.get(f"/contractors/{ramesh.id}").text
    assert "આરી ભરત" in detail and "જરી બોર્ડર" in detail
    # The stored names are untouched (statements and matching use them).
    session.refresh(ramesh)
    assert ramesh.name == "Rameshbhai"
    assert session.exec(select(Batch).where(Batch.item == "Aari embroidery")).first()


def test_gujarati_spelling_from_wispr_finds_the_contractor(demo_client, session) -> None:
    worker = demo_worker(session)
    ledgers = ledger_view.load_ledgers(session, worker.id or 0)
    found = compose.fuzzy_contractors("રમેશભાઈ", ledgers)
    assert [x.contractor.name for x in found] == ["Rameshbhai"]
    assert [x.contractor.name for x in compose.fuzzy_contractors("सेठजी", ledgers)] == ["Sethji"]


def test_contractor_search_matches_any_script(demo_client) -> None:
    html = demo_client.get("/contractors?q=શેઠ", headers={"HX-Request": "true"}).text
    assert "Sethji" in html and "Rameshbhai" not in html


# --- Onboarding by voice ---


def test_onboarding_name_then_sheth(client: TestClient, session: Session) -> None:
    login(client, lang="gu")
    page = client.get("/onboarding/name?lang=gu").text
    assert "1 / 3" not in page and "2 / 3" in page
    assert "તમારું નામ શું છે?" in page and "તમે કોના માટે કામ કરો છો? શેઠનું નામ બોલો." in page
    assert "હા, આગળ" in page and "ખોટું સંભળાયું? ફરી બોલો" in page
    client.post("/onboarding", data={"lang": "gu", "name": "ગીતા બેન", "sheth": "રમેશભાઈ"})
    worker = session.exec(select(Worker).where(Worker.name == "ગીતા બેન")).one()
    sheth = session.exec(select(Contractor).where(Contractor.worker_id == worker.id)).one()
    assert sheth.name == "રમેશભાઈ"  # kept as she said it


def test_onboarding_without_sheth_or_as_karkhana_adds_no_contractor(
    client: TestClient, session: Session
) -> None:
    login(client)
    client.post("/onboarding", data={"lang": "hinglish", "name": "Asha", "mode": "karkhana",
                                     "sheth": "Kantaben"})  # fmt: skip
    worker = session.exec(select(Worker).where(Worker.name == "Asha")).one()
    assert not session.exec(select(Contractor).where(Contractor.worker_id == worker.id)).all()


def test_language_buttons_can_speak_their_name(client: TestClient) -> None:
    html = client.get("/onboarding").text
    assert html.count("/tts?key=") == 4


# --- Copy: every new string exists in all four languages ---

NEW_PREFIXES = (
    "alert_short", "mic_", "munim_", "ev_", "listen_", "ex_", "ask_say", "ask_unclear",
    "confirm_redo", "confirm_by_hand", "confirm_only", "preview_", "key_", "sheth_",
    "batch_took", "legend_", "money_", "onb_", "send_hisaab",
)  # fmt: skip
NEW_KEYS = [k for k in en.STRINGS if k.startswith(NEW_PREFIXES)]


@pytest.mark.parametrize("module", [gu, hi, hinglish], ids=["gu", "hi", "hinglish"])
def test_new_strings_are_translated(module) -> None:
    assert len(NEW_KEYS) > 50
    assert [k for k in NEW_KEYS if k not in module.STRINGS] == []


def test_payment_rows_unchanged_by_display(session: Session) -> None:
    """Display names never reach the stored rows (the copies are detached)."""
    worker = session.exec(select(Worker).where(Worker.is_demo)).first()
    assert worker is not None
    before = [c.name for c in session.exec(select(Contractor)).all()]
    names.localized(ledger_view.load_ledgers(session, worker.id or 0), "gu")
    session.commit()
    assert [c.name for c in session.exec(select(Contractor)).all()] == before
    assert session.exec(select(Payment)).first() is not None

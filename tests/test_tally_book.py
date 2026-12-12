"""NGO feedback round: no double entries, several contractors, work split with helpers,
unworked pieces handed back, and "111 diye, jisme se 19 reject" read as one entry."""

import datetime as dt
import html
import json
import re
from collections.abc import Iterator
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app import clock
from app.ai.extract import get_extractor, get_split_extractor
from app.db import get_engine, unique_contractor_names
from app.ledger import engine as le
from app.ledger import shares as ls
from app.main import app
from app.models import (
    Batch,
    Contractor,
    HandBack,
    Payment,
    Rejection,
    ReturnEntry,
    VoiceLog,
    Worker,
    WorkShare,
)
from app.schemas import ParsedActions, ParsedEvent, ParsedSplit, SplitShare
from app.services.coverage import unplaced_numbers

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
TODAY = clock.today()


class Scripted:
    """Stands in for both extractors: a sentence's actions, or a split."""

    def __init__(self) -> None:
        self.actions: list[ParsedEvent] = []
        self.split = ParsedSplit()

    def __call__(self, text: str, names: list[str], items: list[str] | None = None):
        return ParsedActions(actions=self.actions) if items is not None else self.split


@pytest.fixture
def voice(demo_client: TestClient) -> Iterator[Scripted]:
    v = Scripted()
    app.dependency_overrides[get_extractor] = lambda: v
    app.dependency_overrides[get_split_extractor] = lambda: lambda text, helpers: v.split
    yield v
    app.dependency_overrides.pop(get_extractor)
    app.dependency_overrides.pop(get_split_extractor)


def ev(kind: str, **fields: object) -> ParsedEvent:
    return ParsedEvent(event_type=kind, **fields)  # type: ignore[arg-type]


def say(client: TestClient, voice: Scripted, text: str, *actions: ParsedEvent) -> str:
    voice.actions = list(actions)
    return html.unescape(client.post("/compose", data={"text": text}, headers=HOME).text)


def token(page: str) -> str:
    found = re.search(r'name="token" value="([^"]+)"', page)
    assert found, page
    return found.group(1)


def confirm(client: TestClient, page: str, **form: object):
    return client.post("/compose/confirm", data={"token": token(page), **form}, headers=HOME)


def rows(model):
    with Session(get_engine()) as s:
        return s.exec(select(model)).all()


def batch(pieces: int = 300, handbacks: tuple[int, ...] = ()) -> le.BatchIn:
    backs = tuple(le.ReturnIn(n, TODAY) for n in handbacks)
    return le.BatchIn(1, 1, "Aari", pieces, D("2.00"), TODAY, handbacks=backs)


# --- Ledger maths ---


def test_handed_back_pieces_leave_pending_but_earn_nothing() -> None:
    b = le.BatchIn(1, 1, "Aari", 25, D("3.00"), TODAY, (le.ReturnIn(15, TODAY),), (),
                   (le.ReturnIn(5, TODAY),))  # fmt: skip
    assert (le.pending(b), le.handed_back(b), le.earned(b)) == (5, 5, D("45.00"))
    assert le.batch_rejection_rate(b) == D("0")  # not a rejection of her work
    with pytest.raises(le.LedgerError):
        le.check_can_add(b, 6)
    with pytest.raises(le.LedgerError):
        le.BatchIn(1, 1, "Aari", 10, D("1"), TODAY, (le.ReturnIn(8, TODAY),), (),
                   (le.ReturnIn(3, TODAY),))  # fmt: skip


def test_rejected_out_of_a_total() -> None:
    assert le.accepted_out_of(111, 19) == 92
    assert le.accepted_out_of(10, 10) == 0
    with pytest.raises(le.LedgerError):
        le.accepted_out_of(10, 11)
    for total, rejected in ((0, 0), (-5, 1), (10, -1)):  # nothing given, or a negative part
        with pytest.raises(le.LedgerError):
            le.accepted_out_of(total, rejected)


@pytest.mark.parametrize(
    ("earlier", "asked", "ok", "over", "left"),
    [
        ([], [150, 50, 20, 80], True, 0, 0),  # all 300 shared
        ([], [150, 50, 50], True, 0, 50),  # 250 of 300
        ([], [150, 50, 70, 80], False, 50, 0),  # 350 of 300
        ([200], [150], False, 50, 0),  # earlier shares count too
        ([100], [100], True, 0, 100),
    ],
)
def test_split_never_exceeds_what_she_received(
    earlier: list[int], asked: list[int], ok: bool, over: int, left: int
) -> None:
    check = ls.check_split(batch(300), earlier, asked)
    assert (check.ok, check.over, check.left) == (ok, over, left)


def test_split_limit_and_money() -> None:
    assert ls.shareable(batch(300, handbacks=(25,))) == 275  # unworked pieces went back
    assert not ls.check_split(batch(300, handbacks=(25,)), [], [280]).ok
    with pytest.raises(le.LedgerError):
        ls.check_split(batch(), [], [50, 0])
    with pytest.raises(le.LedgerError):
        ls.check_split(batch(), [], [])
    assert ls.helper_amount(150, D("2.50")) == D("375.00")
    for pieces in (0, -3):
        with pytest.raises(le.LedgerError):
            ls.helper_amount(pieces, D("2.50"))


def test_clock_is_india_time() -> None:
    late_utc = dt.datetime(2026, 12, 11, 20, 0, tzinfo=dt.UTC)  # 01:30 on 12 Dec in India
    assert clock.local_date(late_utc) == dt.date(2026, 12, 12)
    assert clock.local_date(late_utc.replace(tzinfo=None)) == dt.date(2026, 12, 12)


# --- Intent: "111 diye, jisme se 19 reject" ---


def _fresh_batch(client: TestClient, voice: Scripted, pieces: int = 200) -> None:
    got = ev("material_received", contractor_name="Rameshbhai", item="Cloth", pieces=pieces,
             rate_per_piece=2)  # fmt: skip
    sheet = say(client, voice, "new", got)
    assert confirm(client, sheet).status_code == 204


def test_total_with_rejected_part_is_one_entry(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice)
    said = ev("work_returned", contractor_name="Rameshbhai", item="Cloth", pieces=111,
              rejected_pieces=19, rejected_included=True, material_returned=False)  # fmt: skip
    sheet = say(demo_client, voice, "111 piece gave to Rameshbhai, out of which 19 rejected", said)
    assert "Kul diye" in sheet and ">111<" in sheet and ">92<" in sheet and ">19<" in sheet
    assert "Aapne" not in sheet  # every number she said is on the sheet
    assert confirm(demo_client, sheet).status_code == 204
    assert rows(ReturnEntry)[-1].pieces_returned == 92
    assert (rows(Rejection)[-1].pieces, rows(Rejection)[-1].material_returned) == (19, False)


def test_rejected_part_bigger_than_total_is_refused(
    demo_client: TestClient, voice: Scripted
) -> None:
    _fresh_batch(demo_client, voice)
    notice = say(demo_client, voice, "x", ev("work_returned", contractor_name="Rameshbhai",
                                             pieces=10, rejected_pieces=20,
                                             rejected_included=True))  # fmt: skip
    assert "10 mein se 20 reject" in notice and 'name="token"' not in notice


def test_a_dropped_number_is_shown_and_spoken(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice)
    # The old misread: only the rejection came back from the model.
    sheet = say(demo_client, voice, "111 piece gave to Rameshbhai, out of which 19 rejected",
                ev("rejected", contractor_name="Rameshbhai", pieces=19,
                   material_returned=True))  # fmt: skip
    assert "Aapne 111 bhi bola tha" in sheet and 'role="alert"' in sheet


def test_unplaced_numbers_ignore_corrections_dates_and_grouping() -> None:
    returned = ev("work_returned", pieces=180, rejected_pieces=20)
    assert unplaced_numbers("200... nahi 180 wapas diye, 20 reject", [returned]) == []
    got = ev("material_received", pieces=1000, rate_per_piece=2.5, date_said="10 Dec")
    assert unplaced_numbers("10 Dec ko 1,000 piece liye, 2.5 rupiya", [got]) == []
    assert unplaced_numbers("111 diye, 19 reject", [ev("rejected", pieces=19)]) == ["111"]


# --- Unworked pieces handed back ---


def test_handing_back_unworked_pieces(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice, pieces=25)
    sheet = say(demo_client, voice, "time nahi tha, 5 piece bina kaam wapas",
                ev("work_handed_back", contractor_name="Rameshbhai", item="Cloth",
                   pieces=5))  # fmt: skip
    assert "Bina kaam wapas diya" in sheet and "reject nahi hai" in sheet
    assert confirm(demo_client, sheet).status_code == 204
    back = rows(HandBack)[-1]
    assert back.pieces == 5
    page = html.unescape(demo_client.get(f"/batches/{back.batch_id}").text)
    assert "Bina kaam wapas" in page and "₹0" in page  # nothing earned on that batch yet
    activity = html.unescape(demo_client.get("/activity").text)
    assert "Rameshbhai ko 5 piece bina kaam wapas diye" in activity


# --- No double entries ---


def test_same_entry_twice_needs_her_say_so(demo_client: TestClient, voice: Scripted) -> None:
    pay = ev("payment", contractor_name="Sethji", amount=250)
    assert confirm(demo_client, say(demo_client, voice, "a", pay)).status_code == 204
    before = len(rows(Payment))
    again = say(demo_client, voice, "b", pay)
    assert "pehle se save hai" in again and 'name="again"' in again
    refused = html.unescape(confirm(demo_client, again).text)
    assert "Entry 1 aaj ke liye pehle se save hai" in refused
    assert len(rows(Payment)) == before  # refused, and the sheet stays open:
    assert 'id="sheet-root"' not in refused
    assert confirm(demo_client, again, again="0").status_code == 204  # she says it is new
    assert len(rows(Payment)) == before + 1


def test_one_contractor_per_name(demo_client: TestClient, voice: Scripted) -> None:
    first = say(demo_client, voice, "a", ev("payment", contractor_name="Rahul Mistry", amount=50))
    assert confirm(demo_client, first).status_code == 204
    second = say(demo_client, voice, "b", ev("payment", contractor_name="rahul-mistry", amount=60))
    assert "Naya" not in second  # matched, not a second Rahul Mistry
    confirm(demo_client, second)
    rahuls = [c for c in rows(Contractor) if c.name_key == "rahulmistry"]
    assert len(rahuls) == 1
    with Session(get_engine()) as s, pytest.raises(IntegrityError):
        s.add(Contractor(worker_id=rahuls[0].worker_id, name="RAHUL MISTRY"))
        s.commit()


def test_old_databases_get_name_keys_and_the_index(session: Session) -> None:
    worker = Worker(name="W")
    session.add(worker)
    session.commit()
    session.add(Contractor(worker_id=worker.id or 0, name="Kanta ben"))
    session.commit()
    unique_contractor_names(get_engine())
    session.expire_all()
    assert session.exec(select(Contractor)).one().name_key == "kantaben"


# --- Several contractors ---


def test_home_lists_each_contractor_with_her_dues(demo_client: TestClient) -> None:
    home = html.unescape(demo_client.get("/").text)
    assert "Aapke baaki paise" in home and "Rameshbhai" in home and "₹640" in home
    people = html.unescape(demo_client.get("/contractors").text)
    assert "Rameshbhai" in people and "Sethji" in people


# --- Splitting work with fellow workers ---


def _batch_id(pieces: int) -> int:
    return next(b.id for b in rows(Batch) if b.pieces_in == pieces and b.item == "Cloth")


def split_say(client: TestClient, voice: Scripted, batch_id: int, *shares: tuple[str, int | None]):
    voice.split = ParsedSplit(shares=[SplitShare(helper=n, pieces=p) for n, p in shares])
    reply = client.post(f"/batches/{batch_id}/split", data={"text": "split"}, headers=HOME)
    return html.unescape(reply.text)


def test_split_tallies_then_saves(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice, pieces=300)
    bid, due_before = _batch_id(300), html.unescape(demo_client.get("/").text).count("₹640")
    assert "Kaam baanto" in demo_client.get(f"/batches/{bid}/split").text
    sheet = split_say(demo_client, voice, bid, ("Asha", 150), ("Meena", 50), ("Rekha", 20))
    assert "Asha" in sheet and ">150<" in sheet and "₹300" in sheet  # 150 x ₹2
    assert "Aapke paas" in sheet and ">80<" in sheet  # 300 - 220 stays with her
    assert demo_client.post(f"/batches/{bid}/split/confirm", data={"token": token(sheet)},
                            headers=HOME).status_code == 204  # fmt: skip
    demo_client.post(f"/batches/{bid}/split/confirm", data={"token": token(sheet)}, headers=HOME)
    assert sorted((s.helper, s.pieces) for s in rows(WorkShare)) == [
        ("Asha", 150),
        ("Meena", 50),
        ("Rekha", 20),
    ]  # fmt: skip  (a double tap saved nothing twice)
    page = html.unescape(demo_client.get(f"/batches/{bid}").text)
    assert "Baanta: 220 piece" in page and "Inhe abhi dena hai: ₹440" in page
    # Informal: the contractor's book does not move.
    assert html.unescape(demo_client.get("/").text).count("₹640") == due_before


def test_split_over_the_limit_is_spoken_and_shown(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice, pieces=300)
    bid = _batch_id(300)
    problem = split_say(demo_client, voice, bid, ("Asha", 150), ("Meena", 200))
    assert "Aapko 300 piece mile the, par aap 350 baant rahi hain. Yeh 50 zyada hai" in problem
    assert 'role="alert"' in problem and "x-init" in problem  # read out once by itself
    assert 'name="token"' not in problem and rows(WorkShare) == []
    assert rows(VoiceLog)[-1].event_type == "split"  # still in the audit trail


def test_split_counts_earlier_shares(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice, pieces=300)
    bid = _batch_id(300)
    sheet = split_say(demo_client, voice, bid, ("Asha", 200))
    demo_client.post(f"/batches/{bid}/split/confirm", data={"token": token(sheet)}, headers=HOME)
    problem = split_say(demo_client, voice, bid, ("Meena", 150))
    assert "200 pehle baant chuki hain. 150 aur dene se 50 zyada" in problem


def test_split_asks_for_a_missing_count_and_merges_names(
    demo_client: TestClient, voice: Scripted
) -> None:
    _fresh_batch(demo_client, voice, pieces=300)
    bid = _batch_id(300)
    assert "Noor ko kitne piece diye?" in split_say(demo_client, voice, bid, ("Noor", None))
    sheet = split_say(demo_client, voice, bid, ("Asha", 50), ("asha", 20))
    assert sheet.count(">Asha<") == 1 and ">70<" in sheet


def test_helper_marked_paid(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice, pieces=300)
    bid = _batch_id(300)
    sheet = split_say(demo_client, voice, bid, ("Asha", 100))
    demo_client.post(f"/batches/{bid}/split/confirm", data={"token": token(sheet)}, headers=HOME)
    share = rows(WorkShare)[0]
    demo_client.post(f"/shares/{share.id}/paid")
    assert rows(WorkShare)[0].paid_on == TODAY
    assert "Paisa diya" in demo_client.get(f"/batches/{bid}").text


# --- Shorter screens ---


def test_contractor_page_puts_open_work_first(demo_client: TestClient) -> None:
    ramesh = next(c for c in rows(Contractor) if c.name == "Rameshbhai")
    page = html.unescape(demo_client.get(f"/contractors/{ramesh.id}").text)
    assert "Maal ka hisaab" in page and "Poora hua kaam" in page
    assert page.index("Kaam baanto") < page.index("Poora hua kaam")  # open work first
    assert 'href="/batches/' in page


def test_contractor_page_opens_when_he_paid_in_advance(demo_client: TestClient) -> None:
    # Paid more than she earned: nothing is left to get, and the page must still open.
    ramesh = next(c for c in rows(Contractor) if c.name == "Rameshbhai")
    with Session(get_engine()) as s:
        s.add(Payment(contractor_id=ramesh.id or 0, amount=D("5000"), date=TODAY))
        s.commit()
    reply = demo_client.get(f"/contractors/{ramesh.id}")
    assert reply.status_code == 200 and "₹0" in html.unescape(reply.text)


@pytest.mark.parametrize("path", ["/activity", "/alerts", "/more"])
def test_secondary_pages_open(demo_client: TestClient, path: str) -> None:
    assert demo_client.get(path).status_code == 200


@pytest.mark.parametrize("path", ["/activity", "/alerts", "/more"])
def test_secondary_pages_open_for_karkhana(client: TestClient, path: str) -> None:
    client.post("/onboarding/demo", data={"who": "karkhana"})
    assert client.get(path).status_code == 200


def test_karkhana_batches_cannot_be_split(client: TestClient) -> None:
    client.post("/onboarding/demo", data={"who": "karkhana"})
    karigars = {c.id for c in rows(Contractor) if c.kind == "karigar"}
    karigar_batch = next(b for b in rows(Batch) if b.contractor_id in karigars)
    assert client.get(f"/batches/{karigar_batch.id}").status_code == 200
    assert client.get(f"/batches/{karigar_batch.id}/split").status_code == 404


# --- Recorded real model outputs (tests/fixtures), no network ---

FIXTURES = Path(__file__).parent / "fixtures"


def recorded(path: str) -> dict:
    return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("name", "total", "rejected"),
    [("rejected_out_of_en", 111, 19), ("rejected_out_of_hinglish", 111, 19),
     ("rejected_out_of_gu", 100, 10)],
)  # fmt: skip
def test_recorded_out_of_sentences_keep_both_numbers(name: str, total: int, rejected: int) -> None:
    data = recorded(f"extract/{name}.json")
    got = ParsedEvent.model_validate(data["output"])
    assert (got.event_type, got.pieces, got.rejected_pieces) == ("work_returned", total, rejected)
    assert got.rejected_included is True
    assert unplaced_numbers(data["text"], [got]) == []
    assert le.accepted_out_of(total, rejected) == total - rejected


def test_recorded_hand_back_and_split() -> None:
    back = ParsedEvent.model_validate(recorded("extract/handed_back.json")["output"])
    assert (back.event_type, back.pieces) == ("work_handed_back", 25)
    split = ParsedSplit.model_validate(recorded("extract_split/four_helpers.json")["output"])
    said = [(s.helper, s.pieces) for s in split.shares]
    assert said == [("Asha", 150), ("Meena", 50), ("Rekha", 20), ("Kamla ben", 80)]
    assert ls.check_split(batch(300), [], [n or 0 for _, n in said]).ok  # exactly 300 of 300


def test_compose_reads_the_recorded_111_sentence(demo_client: TestClient, voice: Scripted) -> None:
    _fresh_batch(demo_client, voice)
    data = recorded("extract/rejected_out_of_en.json")
    got = ParsedEvent.model_validate(data["output"]).model_copy(
        update={"contractor_name": "Rameshbhai", "material_returned": True}
    )
    sheet = say(demo_client, voice, data["text"].replace("rahul mistry", "Rameshbhai"), got)
    assert confirm(demo_client, sheet).status_code == 204
    assert (rows(ReturnEntry)[-1].pieces_returned, rows(Rejection)[-1].pieces) == (92, 19)

"""Phase 10: several entries in one sentence -> one stacked confirm sheet -> all or nothing."""

import datetime as dt
import json
import re
from collections.abc import Iterator
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import clock
from app.ai.extract import get_extractor
from app.i18n import get_strings
from app.ledger import engine as le
from app.main import app
from app.models import Batch, Contractor, Payment, Rejection, ReturnEntry, VoiceLog, WorkDay
from app.schemas import ParsedActions, ParsedEvent
from app.seed import seed_demo
from app.services import stack
from app.services.compose import PendingEvent
from app.services.events import AlreadySaved, apply_many
from app.services.ledger_view import load_ledgers
from app.web import read_tts_key

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
T = get_strings("hinglish")
TODAY = clock.today()
YESTERDAY = TODAY - dt.timedelta(days=1)
FIXTURES = Path(__file__).parent / "fixtures"


def ev(kind: str, **fields: object) -> ParsedEvent:
    return ParsedEvent(event_type=kind, **fields)  # type: ignore[arg-type]


THREE = [
    ev("material_received", contractor_name="Rameshbhai", item="Zari border", pieces=200,
       rate_per_piece=3),
    ev("work_returned", contractor_name="Rameshbhai", pieces=150, date_said="kal"),
    ev("payment", contractor_name="Rameshbhai", amount=500),
]  # fmt: skip


class Scripted:
    def __init__(self) -> None:
        self.result: ParsedActions | ParsedEvent = ParsedActions()

    def __call__(self, text: str, names: list[str], items: list[str]):
        return self.result


@pytest.fixture
def voice(demo_client: TestClient) -> Iterator[Scripted]:
    v = Scripted()
    app.dependency_overrides[get_extractor] = lambda: v
    yield v
    app.dependency_overrides.pop(get_extractor)


def say(client: TestClient, voice: Scripted, actions: list[ParsedEvent], draft: str = "") -> str:
    voice.result = ParsedActions(actions=actions)
    return client.post("/compose", data={"text": "sentence", "draft": draft}, headers=HOME).text


def field(html: str, name: str) -> str:
    match = re.search(rf'name="{name}" value="([^"]+)"', html)
    assert match, html
    return match.group(1)


def confirm(client: TestClient, html: str, **form: object):
    return client.post("/compose/confirm", data={"token": field(html, "token"), **form},
                       headers=HOME)  # fmt: skip


# --- Recorded model outputs ---


def test_every_fixture_validates_as_actions() -> None:
    singles = sorted((FIXTURES / "extract").glob("*.json"))
    multis = sorted((FIXTURES / "extract_multi").glob("*.json"))
    assert len(multis) >= 4
    for f in singles:  # older single-event fixtures are wrapped
        parsed = ParsedActions.model_validate(json.loads(f.read_text("utf-8"))["output"])
        assert len(parsed.actions) == 1
    three = json.loads((FIXTURES / "extract_multi" / "three_hinglish.json").read_text("utf-8"))
    actions = ParsedActions.model_validate(three["output"]).actions
    assert [a.event_type for a in actions] == ["material_received", "work_returned", "payment"]
    assert actions[1].date_said == "kal" and actions[2].amount == 500


# --- The research-plan sentence ---


def test_three_actions_save_with_one_tap(
    demo_client: TestClient, voice: Scripted, session: Session
) -> None:
    sheet = say(demo_client, voice, THREE)
    assert T["stack_title"].format(n=3) in sheet and T["confirm_all"] in sheet
    assert "1 / 3" in sheet and "3 / 3" in sheet and sheet.count('name="keep"') == 3
    assert f"{T['label_date']}: " in sheet  # the return happened yesterday
    spoken = read_tts_key(re.search(r"/tts\?key=([^'\"]+)", sheet).group(1))  # type: ignore[union-attr]
    assert spoken is not None and spoken[0].endswith("सब सही है?")  # one question at the end
    assert spoken[0].count("सही है?") == 1

    assert confirm(demo_client, sheet, keep=[0, 1, 2]).status_code == 204
    zari = session.exec(
        select(Batch).where(Batch.pieces_in == 200, Batch.item == "Zari border")
    ).one()
    back = session.exec(select(ReturnEntry).where(ReturnEntry.batch_id == zari.id)).one()
    assert back.pieces_returned == 150 and back.date == YESTERDAY  # FIFO found action 1's batch
    assert (
        session.exec(
            select(Payment).where(Payment.amount == D("500.00"), Payment.contractor_id == 1)
        )
        .one()
        .date
        == TODAY
    )
    ramesh = load_ledgers(session, 1)[0]
    assert le.summarize(ramesh.batch_inputs(), ramesh.payment_inputs()).due == D("590.00")
    log = session.exec(select(VoiceLog).order_by(VoiceLog.id.desc())).first()  # type: ignore[union-attr]
    assert log is not None and log.confirmed and log.event_type == "multi"
    assert len(json.loads(log.parsed_json or "{}")["actions"]) == 3
    assert session.exec(select(WorkDay).where(WorkDay.date == YESTERDAY)).first() is not None


def test_removed_card_is_not_saved(
    demo_client: TestClient, voice: Scripted, session: Session
) -> None:
    sheet = say(demo_client, voice, THREE)
    confirm(demo_client, sheet, keep=[0, 2])
    zari = session.exec(
        select(Batch).where(Batch.pieces_in == 200, Batch.item == "Zari border")
    ).one()
    assert session.exec(select(ReturnEntry).where(ReturnEntry.batch_id == zari.id)).first() is None
    assert (
        session.exec(
            select(Payment).where(Payment.amount == D("500.00"), Payment.contractor_id == 1)
        ).first()
        is not None
    )


def test_nothing_kept_and_double_tap(demo_client: TestClient, voice: Scripted) -> None:
    sheet = say(demo_client, voice, THREE)
    assert T["err_nothing_kept"] in confirm(demo_client, sheet).text
    assert confirm(demo_client, sheet, keep=[0, 1, 2]).status_code == 204
    assert confirm(demo_client, sheet, keep=[0, 1, 2]).status_code == 204  # nothing twice


def test_new_contractor_then_its_return_all_or_nothing(
    demo_client: TestClient, voice: Scripted, session: Session
) -> None:
    actions = [
        ev("material_received", contractor_name="Kantaben", item="Papad", pieces=50,
           rate_per_piece=1),
        ev("work_returned", contractor_name="Kantaben", pieces=20),
    ]  # fmt: skip
    sheet = say(demo_client, voice, actions)
    assert sheet.count(T["new_contractor"]) == 2
    assert T["depends_note"].format(base=1) in sheet
    # Dropping action 1 leaves action 2 pointing at nothing: she is told which entries
    # belong together, and nothing at all is saved.
    notice = confirm(demo_client, sheet, keep=[1]).text
    assert T["err_depends"].format(i=2, base=1) in notice
    assert (
        session.exec(
            select(Contractor).where(Contractor.name == "Kantaben", Contractor.worker_id == 1)
        ).first()
        is None
    )

    sheet = say(demo_client, voice, actions)
    assert confirm(demo_client, sheet, keep=[0, 1]).status_code == 204
    kanta = session.exec(
        select(Contractor).where(Contractor.name == "Kantaben", Contractor.worker_id == 1)
    ).one()
    batch = session.exec(select(Batch).where(Batch.contractor_id == kanta.id)).one()
    assert session.exec(select(ReturnEntry).where(ReturnEntry.batch_id == batch.id)).one()


# --- One question at a time ---


def test_questions_one_at_a_time_with_step_label(
    demo_client: TestClient, voice: Scripted, session: Session
) -> None:
    actions = [
        ev("material_received", contractor_name="Meenaben", item="Kite", pieces=30),
        ev("payment", contractor_name="Sethji"),
    ]
    ask = say(demo_client, voice, actions)
    assert "1 / 2" in ask and T["ask_rate"] in ask
    ask = say(demo_client, voice, [], draft=field(ask, "draft"))  # typed answer must parse
    assert T["ask_rate"] in ask  # nothing usable was typed: same question again
    voice.result = ParsedActions()
    ask = demo_client.post("/compose", data={"text": "2.5 rupiya", "draft": field(ask, "draft")},
                           headers=HOME).text  # fmt: skip
    assert "2 / 2" in ask and T["ask_amount"] in ask
    sheet = demo_client.post("/compose", data={"text": "३०० rupiya", "draft": field(ask, "draft")},
                             headers=HOME).text  # fmt: skip
    assert "₹2.50" in sheet and "₹300" in sheet
    confirm(demo_client, sheet, keep=[0, 1])
    assert session.exec(select(Payment).where(Payment.amount == D("300.00"))).one()


def test_unclear_day_asks_with_date_chips(demo_client: TestClient, voice: Scripted) -> None:
    actions = [
        ev("payment", contractor_name="Rameshbhai", amount=100, date_said="pichhle mahine"),
        ev("payment", contractor_name="Sethji", amount=50),
    ]
    ask = say(demo_client, voice, actions)
    assert T["ask_date"] in ask and T["date_yesterday"] in ask and "1 / 2" in ask
    sheet = demo_client.post("/compose/answer", headers=HOME, data={
        "draft": field(ask, "draft"), "field": "date", "value": YESTERDAY.isoformat(),
    }).text  # fmt: skip
    assert f"{T['label_date']}: " in sheet and 'name="keep"' in sheet
    bad = {"draft": field(ask, "draft"), "field": "date", "value": "someday"}
    assert demo_client.post("/compose/answer", data=bad, headers=HOME).status_code == 400


def test_single_sentence_still_uses_the_old_sheet(demo_client: TestClient, voice: Scripted) -> None:
    sheet = say(demo_client, voice, THREE[2:])
    assert T["confirm_yes"] in sheet and 'name="keep"' not in sheet
    assert T["stack_title"].format(n=1) not in sheet


def test_limits_queries_and_unknowns(demo_client: TestClient, voice: Scripted) -> None:
    assert T["err_too_many_actions"] in say(demo_client, voice, [THREE[2]] * 7)
    assert T["err_not_understood"] in say(demo_client, voice, [ev("unknown")])
    answer = say(demo_client, voice, [ev("query", query_type="due", contractor_name="Rameshbhai")])
    assert "₹640" in answer
    mixed = say(demo_client, voice, [ev("query", query_type="due"), THREE[2]])
    assert T["confirm_yes"] in mixed  # the event is kept...
    assert T["question_skipped"] in mixed  # ...and she is told the question was not answered
    assert T["question_skipped"] not in say(demo_client, voice, [THREE[2]])


def test_notice_names_the_action(demo_client: TestClient, voice: Scripted) -> None:
    html = say(
        demo_client, voice, [THREE[2], ev("work_returned", contractor_name="Sethji", pieces=5)]
    )
    assert "2 / 2 · " in html and T["err_no_open_batch"].format(contractor="Sethji") in html


# --- Units ---


def test_typed_answer_fields(session: Session) -> None:
    worker = seed_demo(session)
    assert worker.id is not None
    ledgers = load_ledgers(session, worker.id)
    base = stack.new_stack("x", 1, [ev("work_returned", pieces=5), ev("rejected", pieces=2)])
    today = dt.date(2026, 12, 13)

    def typed(field_name: str, text: str) -> stack.Stack | None:
        asking = base.model_copy(update={"asking": 1, "asking_field": field_name})
        return stack.typed_answer(asking, text, ledgers, T, today)

    assert typed("material_returned", "Haan").drafts[1].event.material_returned is True  # type: ignore[union-attr]
    assert typed("material_returned", "nahi").drafts[1].event.material_returned is False  # type: ignore[union-attr]
    assert typed("material_returned", "shayad") is None
    assert typed("contractor_id", "ramesh bhai").drafts[1].contractor_id == ledgers[0].id  # type: ignore[union-attr]
    assert typed("contractor_id", "Nobody") is None
    assert typed("date", "parso").drafts[1].event.date_said == "2026-12-11"  # type: ignore[union-attr]
    assert typed("date", "kabhi") is None
    assert typed("item", "Moti").drafts[1].event.item == "Moti"  # type: ignore[union-attr]
    assert typed("pieces", "zero 0") is None  # 0 pieces is not an answer
    assert typed("unknown_field", "5") is None


def test_apply_many_guards(session: Session) -> None:
    worker = seed_demo(session)
    assert worker.id is not None
    log = VoiceLog(worker_id=worker.id, raw_text="x")
    session.add(log)
    session.commit()
    assert log.id is not None
    future = PendingEvent(kind="payment", log_id=log.id, contractor_id=1, amount=D("5"),
                          date=clock.today() + dt.timedelta(days=1))  # fmt: skip
    with pytest.raises(le.LedgerError):
        apply_many(session, worker.id, log.id, [(future, True)], clock.today())
    session.rollback()
    orphan = PendingEvent(kind="work_returned", log_id=log.id, contractor_id=-1, batch_id=-1,
                          pieces=3)  # fmt: skip
    with pytest.raises(le.LedgerError):
        apply_many(session, worker.id, log.id, [(orphan, True)], clock.today())
    session.rollback()
    batch_only = orphan.model_copy(update={"contractor_id": 1})
    with pytest.raises(le.LedgerError):
        apply_many(session, worker.id, log.id, [(batch_only, True)], clock.today())
    session.rollback()
    ok = PendingEvent(kind="payment", log_id=log.id, contractor_id=1, amount=D("5"))
    apply_many(session, worker.id, log.id, [(ok, True)], clock.today())
    with pytest.raises(AlreadySaved):
        apply_many(session, worker.id, log.id, [(ok, True)], clock.today())


def test_simulate_rejection_and_payment(session: Session) -> None:
    worker = seed_demo(session)
    assert worker.id is not None
    ledgers = load_ledgers(session, worker.id)
    open_batch = next(b for b in ledgers[0].batch_inputs() if le.pending(b))
    rej = PendingEvent(kind="rejected", log_id=1, contractor_id=1, batch_id=open_batch.id,
                       rejected_pieces=4, material_returned=False, slot=0)  # fmt: skip
    after = stack.simulate(ledgers, rej, TODAY)
    batch = next(b for b in after[0].batch_inputs() if b.id == open_batch.id)
    assert le.rejected(batch) == le.rejected(open_batch) + 4
    pay = PendingEvent(kind="payment", log_id=1, new_contractor="Naya", amount=D("9"), slot=1)
    after = stack.simulate(after, pay, TODAY)
    assert after[-1].id == stack.placeholder(1) and after[-1].payments[0].amount == D("9")
    assert len(ledgers[0].rejections) == len(load_ledgers(session, worker.id)[0].rejections)
    assert session.exec(select(Rejection).where(Rejection.pieces == 4)).first() is None

"""Phase 13: paper khata import (photo -> stacked confirm) and material given per batch."""

import datetime as dt
import html
import json
import re
from collections.abc import Iterator
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import clock
from app.ai import vision
from app.ai.extract import AIKeyMissing, ExtractionFailed, get_extractor
from app.ai.llm import AllProvidersFailed, LLMChain, NoProviderConfigured, get_vision_chain
from app.ai.prompts import build_system_prompt
from app.ai.vision import get_register_reader
from app.i18n import format_date, get_strings
from app.main import app
from app.models import Batch, Contractor, MaterialIssue, VoiceLog, Worker
from app.schemas import ParsedActions, ParsedEvent

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
EN, HL = get_strings("en"), get_strings("hinglish")
TODAY = clock.today()
FIXTURES = Path(__file__).parent / "fixtures" / "extract_khata"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 100


def ev(kind: str, **fields: object) -> ParsedEvent:
    return ParsedEvent(event_type=kind, **fields)  # type: ignore[arg-type]


class Scripted:
    def __init__(self) -> None:
        self.result: ParsedActions | Exception = ParsedActions()
        self.calls: list[tuple] = []

    def __call__(self, *args: object, **kw: object) -> ParsedActions:
        self.calls.append(args)
        if isinstance(self.result, Exception):
            raise self.result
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


@pytest.fixture
def camera() -> Iterator[Scripted]:
    c = Scripted()
    app.dependency_overrides[get_register_reader] = lambda: c
    yield c
    app.dependency_overrides.pop(get_register_reader)


def say(client: TestClient, voice: Scripted, actions: list[ParsedEvent], **form: str) -> str:
    voice.result = ParsedActions(actions=actions)
    return html.unescape(client.post("/compose", data={"text": "x", **form}, headers=HOME).text)


def field(page: str, name: str) -> str:
    found = re.search(rf'name="{name}" value="([^"]+)"', page)
    assert found, page
    return found.group(1)


def confirm(client: TestClient, sheet: str, keep: int = 1) -> None:
    data = {"token": field(sheet, "token"), "keep": [str(i) for i in range(keep)]}
    response = client.post("/compose/confirm", data=data, headers=HOME)
    assert response.status_code == 204, response.text


def karigar(session: Session, name: str) -> Contractor:
    return session.exec(select(Contractor).where(Contractor.name == name,
                                                 Contractor.kind == "karigar")).one()  # fmt: skip


def issues(session: Session, name: str) -> list[MaterialIssue]:
    ids = [b.id for b in session.exec(select(Batch).where(
        Batch.contractor_id == karigar(session, name).id)).all()]  # fmt: skip
    return [m for m in session.exec(select(MaterialIssue)).all() if m.batch_id in ids]


# --- Material given per batch ---


def test_demo_flags_silk_on_finished_work(owner: TestClient, session: Session) -> None:
    home = html.unescape(owner.get("/").text)
    farida = karigar(session, "Farida")
    day = format_date(TODAY - dt.timedelta(days=2), "en")
    alert = f"Farida still has 2 meter of Silk from the Aari embroidery work of {day}"
    assert alert in home  # beside the late order: Home shows one of each kind
    assert EN["materials_out_title"] in html.unescape(owner.get("/alerts").text)
    assert "Farida still has 2 meter of Silk from finished work." in home  # the brief
    page = html.unescape(owner.get(f"/contractors/{farida.id}").text)
    assert EN["materials_title"] in page and "border-warning" in page
    silk = issues(session, "Farida")[0]
    meena = html.unescape(owner.get(f"/contractors/{karigar(session, 'Meena').id}").text)
    assert "0.75 kg" in meena and "border-warning" not in meena  # her work is still out
    done = owner.post(f"/materials/{silk.id}/settle", follow_redirects=False)
    assert done.headers["location"] == f"/contractors/{farida.id}"
    session.refresh(silk)
    assert silk.settled_at == TODAY
    assert EN["materials_out_title"] not in owner.get("/").text
    assert EN["material_used"] in owner.get(f"/contractors/{farida.id}").text
    assert owner.post("/materials/99999/settle").status_code == 404


def test_settle_is_karkhana_only(demo_client: TestClient) -> None:
    assert demo_client.post("/materials/1/settle").status_code == 404


def test_give_material_by_voice(owner: TestClient, voice: Scripted, session: Session) -> None:
    sheet = say(owner, voice, [ev("material_issued", contractor_name="Meena", material="silk",
                                  quantity=2, unit="meter")])  # fmt: skip
    assert EN["title_material_issued"] in sheet and "2 meter" in sheet and "Zari border" in sheet
    confirm(owner, sheet)
    made = [m for m in issues(session, "Meena") if m.material == "Silk"]
    assert len(made) == 1 and made[0].quantity == D("2.00") and made[0].unit == "meter"


def test_material_with_work_given_in_the_same_sentence(
    owner: TestClient, voice: Scripted, session: Session
) -> None:
    sheet = say(owner, voice, [
        ev("work_given", contractor_name="Farida", item="Aari", pieces=10, rate_per_piece=3),
        ev("material_issued", contractor_name="Farida", material="Silk", quantity=1,
           unit="meter"),
    ])  # fmt: skip
    assert EN["depends_note"].format(base=1) in sheet
    confirm(owner, sheet, keep=2)
    newest = session.exec(select(Batch).where(Batch.contractor_id == karigar(session, "Farida").id)
                          .order_by(Batch.id.desc())).first()  # type: ignore[union-attr]  # fmt: skip
    assert newest and newest.pieces_in == 10
    assert any(
        m.batch_id == newest.id and m.quantity == D("1.00") for m in issues(session, "Farida")
    )


def test_material_questions(owner: TestClient, voice: Scripted, session: Session) -> None:
    sunita = karigar(session, "Sunita ben")
    give = [ev("work_given", contractor_name="Sunita ben", item="Zari border", pieces=5,
               rate_per_piece=4)]  # fmt: skip
    confirm(owner, say(owner, voice, give))  # now two open batches
    ask = say(owner, voice, [ev("material_issued", contractor_name="Sunita ben")])
    assert EN["ask_which_batch"] in ask
    chip = re.findall(r'&#34;value&#34;: &#34;(\d+)&#34;|"value": "(\d+)"', ask)
    batch_id = next(a or b for a, b in chip)
    draft = field(ask, "draft")
    reply = html.unescape(owner.post("/compose/answer", headers=HOME, data={
        "draft": draft, "field": "batch_id", "value": batch_id}).text)  # fmt: skip
    assert EN["ask_material_name"] in reply
    typed = say(owner, voice, [ev("material_issued", contractor_name="Sunita ben",
                                  material="Moti")], draft=field(reply, "draft"))  # fmt: skip
    assert EN["ask_material_qty"] in typed
    assert sunita.id is not None


def test_material_back(owner: TestClient, voice: Scripted, session: Session) -> None:
    ask = say(owner, voice, [ev("material_back", contractor_name="Meena")])
    assert EN["ask_material_back_qty"] in ask and "0.75 kg" in ask
    too_much = say(owner, voice, [ev("material_back", contractor_name="Meena", quantity=1)])
    assert "Only 0.75 kg of Zari dhaga is out." in too_much
    sheet = say(owner, voice, [ev("material_back", contractor_name="Meena", quantity=0.25,
                                  unit="kg")])  # fmt: skip
    assert EN["title_material_back"] in sheet
    confirm(owner, sheet)
    zari = next(m for m in issues(session, "Meena") if m.material == "Zari dhaga")
    session.refresh(zari)
    assert zari.returned_quantity == D("0.50")


def test_which_material_came_back(owner: TestClient, voice: Scripted, session: Session) -> None:
    confirm(owner, say(owner, voice, [ev("material_issued", contractor_name="Meena",
                                         material="Silk", quantity=3, unit="meter")]))  # fmt: skip
    ask = say(owner, voice, [ev("material_back", contractor_name="Meena", quantity=1)])
    assert EN["ask_which_material"] in ask and "Silk 3 meter" in ask and "Zari dhaga 0.75 kg" in ask
    named = say(owner, voice, [ev("material_back", contractor_name="Meena", material="silk",
                                  quantity=1)])  # fmt: skip
    assert EN["title_material_back"] in named and "1 meter" in named


def test_material_notices_in_an_empty_book(client: TestClient, voice: Scripted) -> None:
    client.post("/onboarding", data={"lang": "en", "name": "Asha", "mode": "karkhana"})
    given = say(client, voice, [ev("material_issued", contractor_name="Farida", material="silk",
                                   quantity=2)])  # fmt: skip
    assert EN["err_no_batch_for_material"] in given
    assert EN["err_no_material_out"] in say(client, voice, [ev("material_back", quantity=1)])


def test_material_save_guards(owner: TestClient, session: Session) -> None:
    from app.ledger.engine import LedgerError
    from app.services.compose import PendingEvent
    from app.services.events import apply_many

    worker = session.exec(select(Worker).where(Worker.mode == "karkhana")).one()
    meena = karigar(session, "Meena")
    cases = [
        PendingEvent(kind="material_issued", log_id=0, contractor_id=meena.id, batch_id=99999,
                     material="Silk", quantity=D("1")),
        PendingEvent(kind="material_issued", log_id=0, contractor_id=meena.id, batch_id=1),
        PendingEvent(kind="material_back", log_id=0, contractor_id=meena.id, material_id=99999,
                     quantity=D("1")),
    ]  # fmt: skip
    for pending in cases:
        log = VoiceLog(worker_id=worker.id or 0, raw_text="x")
        session.add(log)
        session.commit()
        with pytest.raises(LedgerError):
            apply_many(session, worker.id or 0, log.id or 0, [(pending, False)], TODAY)
        session.rollback()


# --- Paper khata import ---


def rows(n: int) -> ParsedActions:
    return ParsedActions(actions=[
        ev("material_received", contractor_name="Rameshbhai", item="Aari embroidery",
           pieces=10 + i, rate_per_piece=3, date_said=f"{i + 1}/11")
        for i in range(n)
    ])  # fmt: skip


def upload(client: TestClient, said: str = "", data: bytes = JPEG, kind: str = "image/jpeg") -> str:
    response = client.post("/compose/khata", headers=HOME, data={"said": said},
                           files={"photo": ("page.jpg", data, kind)})  # fmt: skip
    return html.unescape(response.text)


def test_khata_page(demo_client: TestClient) -> None:
    assert 'href="/more"' in demo_client.get("/").text  # tools live one tap off Home
    assert 'href="/khata"' in demo_client.get("/more").text
    page = demo_client.get("/khata").text
    assert HL["khata_title"] in page and 'hx-post="/compose/khata"' in page
    assert 'id="compose-result"' in page  # the sheet opens on this page


def test_khata_rows_become_a_stacked_sheet(
    demo_client: TestClient, camera: Scripted, session: Session
) -> None:
    camera.result = rows(12)
    sheet = upload(demo_client, "  Yeh   Rameshbhai ka panna hai ")
    assert HL["stack_title"].format(n=10) in sheet
    assert HL["khata_rows_cut"].format(n=10, cut=2) in sheet
    image, mime, said, names, _items, mode = camera.calls[0]
    assert (image, mime, said, mode) == (
        JPEG,
        "image/jpeg",
        "Yeh Rameshbhai ka panna hai",
        "karigar",
    )
    assert "Rameshbhai" in names
    log = session.exec(select(VoiceLog).order_by(VoiceLog.id.desc())).first()  # type: ignore[union-attr]
    assert (
        log
        and log.source == "photo"
        and log.raw_text == "[khata photo] Yeh Rameshbhai ka panna hai"
    )
    before = len(session.exec(select(Batch)).all())
    confirm(demo_client, sheet, keep=10)
    assert len(session.exec(select(Batch)).all()) == before + 10
    first = session.exec(select(Batch).where(Batch.pieces_in == 10)).one()
    assert (first.date.day, first.date.month) == (1, 11)


def test_khata_one_row_question_is_read_without_the_ai(
    demo_client: TestClient, camera: Scripted, voice: Scripted
) -> None:
    row = ev("material_received", contractor_name="Rameshbhai", item="Aari", rate_per_piece=3)
    camera.result = ParsedActions(actions=[row])
    ask = upload(demo_client)
    assert HL["ask_pieces"] in ask
    voice.result = RuntimeError("the sentence must not be extracted again")  # type: ignore[assignment]
    sheet = html.unescape(demo_client.post("/compose", headers=HOME,
                          data={"text": "40", "draft": field(ask, "draft")}).text)  # fmt: skip
    assert HL["title_received"] in sheet and ">40<" in sheet.replace(" ", "")


@pytest.mark.parametrize(
    ("result", "key"),
    [
        (AIKeyMissing(), "ai_key_missing"),
        (ExtractionFailed(), "err_say_again"),
        (ParsedActions(actions=[ev("query", query_type="due")]), "khata_nothing"),
    ],
)
def test_khata_failures(
    demo_client: TestClient, camera: Scripted, result: object, key: str
) -> None:
    camera.result = result  # type: ignore[assignment]
    assert HL[key] in upload(demo_client)


def test_khata_bad_file(demo_client: TestClient, camera: Scripted) -> None:
    assert HL["parchi_bad_file"] in upload(demo_client, data=b"%PDF", kind="application/pdf")
    assert not camera.calls


class FakeChain:
    def __init__(self, result: object) -> None:
        self.result, self.seen = result, {}

    def generate(self, system: str, user: str, schema: type, image: tuple) -> object:
        self.seen = {"system": system, "user": user, "schema": schema, "image": image}
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_read_register_prompt_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = FakeChain(rows(1))
    monkeypatch.setattr(vision, "get_vision_chain", lambda: chain)
    out = vision.read_register(JPEG, "image/jpeg", "Sethji ka panna", ["Sethji"], [], "karkhana")
    assert out.actions[0].pieces == 10
    assert (
        "register" in chain.seen["system"]
        and "THIS SPEAKER RUNS A KARKHANA" in chain.seen["system"]
    )
    assert "Sethji ka panna" in chain.seen["user"] and chain.seen["image"] == (JPEG, "image/jpeg")
    vision.read_register(JPEG, "image/jpeg", "", [], [])
    assert chain.seen["user"] == "Read this page."
    for error, raised in (
        (NoProviderConfigured(), AIKeyMissing),
        (AllProvidersFailed(), ExtractionFailed),
    ):
        monkeypatch.setattr(vision, "get_vision_chain", lambda e=error: FakeChain(e))
        with pytest.raises(raised):
            vision.read_register(JPEG, "image/jpeg", "", [], [])
    assert get_register_reader() is vision.read_register


def test_vision_chain_has_photo_time_limits() -> None:
    get_vision_chain.cache_clear()
    chain = get_vision_chain()
    assert isinstance(chain, LLMChain) and chain.total_budget_s == 45.0
    assert all(getattr(p, "timeout", 25.0) == 25.0 for p in chain.providers)


def test_prompt_knows_material_events() -> None:
    his = build_system_prompt([], [], "karkhana")
    assert "material_issued" in his and "material_back" in his


def test_recorded_outputs_mean_what_was_said() -> None:
    def actions(name: str) -> list[ParsedEvent]:
        data = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))["output"]
        return ParsedActions.model_validate(data).actions

    (given,) = actions("material_given")
    assert (given.event_type, given.contractor_name, given.quantity) == (
        "material_issued",
        "Farida",
        20,
    )
    assert (given.material or "").casefold() == "silk"
    (back,) = actions("material_back")
    assert (back.event_type, back.contractor_name, back.quantity) == (
        "material_back",
        "Meena",
        0.25,
    )
    page = actions("register_page")
    kinds = [a.event_type for a in page]
    assert kinds == ["material_received", "work_returned", "material_received", "payment"]
    assert [a.pieces for a in page[:3]] == [200, 150, 100] and page[3].amount == 500
    assert page[0].date_said and "12" in page[0].date_said


def test_material_read_back() -> None:
    from app.services import speech
    from app.services.compose import PendingEvent

    given = PendingEvent(kind="material_issued", log_id=1, material="Silk", quantity=D("2.00"),
                         unit="meter")  # fmt: skip
    assert speech.confirm(given, "Meena", EN, ask=False) == "2 meter of Silk given to Meena."
    back = given.model_copy(update={"kind": "material_back", "quantity": D("0.25"), "unit": ""})
    assert speech.confirm(back, "Meena", EN, ask=False) == "Meena gave back 0.25 of Silk."


def test_material_asks_whose_and_matches_the_item(
    owner: TestClient, voice: Scripted, session: Session
) -> None:
    whose = say(owner, voice, [ev("material_issued", material="Silk", quantity=1)])
    assert EN["ask_karigar"] in whose
    give = [ev("work_given", contractor_name="Sunita ben", item="Zari border", pieces=5,
               rate_per_piece=4)]  # fmt: skip
    confirm(owner, say(owner, voice, give))
    sheet = say(owner, voice, [ev("material_issued", contractor_name="Sunita ben", item="zari",
                                  material="Silk", quantity=1, unit="meter")])  # fmt: skip
    assert EN["title_material_issued"] in sheet and "Zari border" in sheet
    back = say(owner, voice, [ev("material_back", quantity=1)])
    assert EN["ask_karigar"] in back
    nothing = say(owner, voice, [ev("material_back", contractor_name="Sunita ben", quantity=1)])
    assert EN["err_no_material_out"] in nothing

"""Phase 7: migration, UPI, private note, parchi audit, income proof, organiser view."""

import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session, select

from app.ai import vision
from app.ai.extract import ExtractionFailed
from app.ai.llm import AllProvidersFailed
from app.ai.providers import GroqProvider, ProviderError
from app.ai.vision import ParchiData, ParchiLine, get_parchi_reader
from app.config import Settings
from app.db import add_missing_columns
from app.i18n import get_strings
from app.main import app
from app.models import IncomeProof, Payment, VoiceLog
from app.routers import phase7
from app.seed import seed_demo, seed_samples
from app.services.ledger_view import load_ledgers
from app.services.organiser import organiser_view
from app.services.parchi import audit
from app.services.statements import build_private_note, build_statement

T = get_strings("hinglish")
TODAY = dt.date(2026, 12, 13)


# --- Migration ---


def test_add_missing_columns_upgrades_old_database(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE worker (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, "
                          "language VARCHAR, pin_hash VARCHAR, upi_id VARCHAR, phone VARCHAR, "
                          "is_demo BOOLEAN, created_at DATETIME)"))  # fmt: skip
        conn.execute(text("INSERT INTO worker (name, is_demo) VALUES ('Old', 0)"))
    added = add_missing_columns(engine)
    assert set(added) == {
        "worker.account_id",
        "worker.area",
        "worker.share_with_organiser",
        "worker.is_sample",
        "worker.mode",
        "worker.business_name",
        "worker.display_name_gu",
        "worker.display_name_hi",
        "worker.munim_autospeak",
    }
    with engine.begin() as conn:
        row = conn.execute(text("SELECT share_with_organiser, is_sample, mode FROM worker")).one()
    assert tuple(row) == (0, 0, "karigar")
    assert add_missing_columns(engine) == []  # idempotent
    assert "area" in {c["name"] for c in inspect(engine).get_columns("worker")}


# --- Statement: UPI line and private organiser note ---


@pytest.fixture
def demo(session: Session) -> int:
    worker = seed_demo(session, today=TODAY)
    assert worker.id is not None
    return worker.id


def test_statement_upi_line_only_when_money_is_due(session: Session, demo: int) -> None:
    ramesh, sethji = load_ledgers(session, demo)
    assert "UPI se bhejein: sunita@okbank" in build_statement(
        ramesh, "S", "hinglish", "sunita@okbank"
    )
    assert "UPI" not in build_statement(sethji, "S", "hinglish", "sunita@okbank")
    assert "UPI" not in build_statement(ramesh, "S", "hinglish")


def test_private_note_has_what_the_polite_statement_leaves_out(session: Session, demo: int) -> None:
    session.add(Payment(contractor_id=1, amount=D("10"), date=TODAY, deduction_amount=D("30"),
                        deduction_agreed=False))  # fmt: skip
    session.commit()
    note = build_private_note(load_ledgers(session, demo)[0], "Sunita ben", "hinglish")
    assert note.startswith("Namaste,\nSunita ben: Rameshbhai ke saath mera hisaab")
    assert "Reject: 4.7%" in note and "Bina manzoori kaata: ₹30" in note
    assert "Uthaane wali baatein:" in note and "bhaav ₹3.00 se ₹2.50" in note
    polite = build_statement(load_ledgers(session, demo)[0], "Sunita ben", "hinglish")
    assert "bhaav ₹3.00 se" not in polite and "manzoori" not in polite


def test_upi_and_organiser_settings(demo_client: TestClient) -> None:
    bad = demo_client.post("/settings/upi", data={"upi_id": "not a upi"}, follow_redirects=False)
    assert bad.headers["location"] == "/settings?upi=invalid"
    demo_client.post("/settings/upi", data={"upi_id": "sunita@okbank"})
    assert 'value="sunita@okbank"' in demo_client.get("/settings").text
    assert "UPI se bhejein: sunita@okbank" in demo_client.get("/share/1").text
    demo_client.post("/settings/organiser", data={"share": "off", "area": "Surat"})
    settings = demo_client.get("/settings").text
    assert "Aap nahi baant rahi hain." in settings and 'value="Surat"' in settings
    demo_client.post("/settings/organiser", data={"share": "on"})
    assert "Aap bina naam ke baant rahi hain." in demo_client.get("/settings").text


def test_private_share_page(demo_client: TestClient) -> None:
    html = demo_client.get("/share/1?to=organiser").text
    assert "Sanstha ke liye nijee sandesh" in html and "Uthaane wali baatein:" in html
    assert "to=organiser" in html  # language toggle keeps the private mode
    assert "Sanstha ko bhejo (private)" in demo_client.get("/contractors/1").text


# --- Parchi photo audit ---


def _parchi(*lines: ParchiLine, name: str | None = "Rameshbhai", total: float | None = 740.0):
    return ParchiData(contractor_name=name, lines=list(lines), total_amount=total)


def test_audit_matches_differs_and_missing(session: Session, demo: int) -> None:
    data = _parchi(
        ParchiLine(item="aari embroidery", pieces=200, rate_per_piece=3.0),
        ParchiLine(item="Aari embroidery", pieces=100, rate_per_piece=2.0),
        ParchiLine(item="Zari border", pieces=140, rate_per_piece=4.0),
        ParchiLine(item="Papad", pieces=50, rate_per_piece=1.0),
    )  # fmt: skip
    result = audit(data, load_ledgers(session, demo), T, None)
    assert result.contractor == "Rameshbhai" and result.differences == 3
    assert [r.status for r in result.rows] == ["match", "differs", "differs", "missing"]
    assert result.rows[1].note == "Bhaav: parchi ₹2.00, aapka hisaab ₹2.50."
    assert result.rows[2].note == "Piece: parchi 140, aapne 150 liye, 150 wapas diye."
    assert (result.parchi_total, result.record_earned, result.record_due) == (
        "₹740",
        "₹1,340",
        "₹640",
    )


def test_audit_unreadable_and_unknown_contractor(session: Session, demo: int) -> None:
    ledgers = load_ledgers(session, demo)
    assert audit(ParchiData(readable=False), ledgers, T, None).readable is False
    unknown = audit(_parchi(ParchiLine(item="Aari", pieces=1), name="Mahesh"), ledgers, T, None)
    assert unknown.rows[0].status == "missing" and unknown.record_due is None
    chosen = audit(_parchi(ParchiLine(item="Agarbatti", pieces=1000, rate_per_piece=0.5),
                           name=None, total=None), ledgers, T, 2)  # fmt: skip
    assert chosen.contractor == "Sethji" and chosen.differences == 0


@pytest.fixture
def reader(demo_client: TestClient):
    calls: list[tuple[bytes, str]] = []
    result: list[ParchiData | Exception] = [_parchi(ParchiLine(item="Aari", pieces=100,
                                                               rate_per_piece=2.0))]  # fmt: skip

    def fake(image: bytes, mime: str, contractors: list[str], items: list[str]) -> ParchiData:
        calls.append((image, mime))
        if isinstance(result[0], Exception):
            raise result[0]
        return result[0]

    app.dependency_overrides[get_parchi_reader] = lambda: fake
    yield calls, result
    app.dependency_overrides.pop(get_parchi_reader)


def upload(client: TestClient, data: bytes = b"\xff\xd8jpeg", mime: str = "image/jpeg"):
    return client.post(
        "/parchi", files={"photo": ("p.jpg", data, mime)}, data={"contractor_id": ""}
    )


def test_parchi_page_flow(demo_client: TestClient, reader) -> None:
    calls, result = reader
    assert "Parchi jaanchein" in demo_client.get("/parchi").text
    html = upload(demo_client).text
    assert calls == [(b"\xff\xd8jpeg", "image/jpeg")]
    assert "1 fark mile" in html and "Bhaav: parchi ₹2.00, aapka hisaab ₹2.50." in html
    from app.db import get_engine

    with Session(get_engine()) as s:
        log = s.exec(select(VoiceLog).where(VoiceLog.event_type == "parchi")).one()
    assert log.raw_text == "[parchi photo]" and "Aari" in (log.parsed_json or "")
    assert "Photo chuniye" in upload(demo_client, mime="application/pdf").text
    assert "Photo chuniye" in upload(demo_client, data=b"").text
    result[0] = ParchiData(readable=False)
    assert "Photo padh nahi paaye" in upload(demo_client).text
    result[0] = ExtractionFailed()
    assert "Dobara boliye" in upload(demo_client).text
    assert "/parchi" in demo_client.get("/more").text


class _Chain:
    def __init__(self, result) -> None:
        self.result, self.args = result, None

    def generate(self, system, user, schema, image=None):
        self.args = (system, image)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_read_parchi_sends_image_and_maps_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    chain = _Chain(ParchiData())
    monkeypatch.setattr(vision, "get_vision_chain", lambda: chain)
    assert vision.get_parchi_reader()(b"img", "image/png", ["Rameshbhai"], ["Aari"]) == ParchiData()
    assert chain.args[1] == (b"img", "image/png") and "Rameshbhai" in chain.args[0]
    monkeypatch.setattr(vision, "get_vision_chain", lambda: _Chain(AllProvidersFailed()))
    with pytest.raises(ExtractionFailed):
        vision.read_parchi(b"img", "image/png", [], [])


def test_groq_refuses_images_so_chain_moves_on() -> None:
    with pytest.raises(ProviderError):
        GroqProvider("k", "m", 1).generate("s", "u", ParchiData, image=(b"x", "image/png"))


# --- Aamdani Pramaan ---


def test_income_proof_pdf_and_public_check(demo_client: TestClient) -> None:
    response = demo_client.get("/earnings/pramaan.pdf")
    assert response.status_code == 200 and response.content.startswith(b"%PDF")
    assert response.headers["content-type"] == "application/pdf"
    code = response.headers["content-disposition"].split("aamdani-pramaan-")[1].rstrip('".pdf')
    from app.db import get_engine

    with Session(get_engine()) as s:
        proof = s.exec(select(IncomeProof).where(IncomeProof.code == code)).one()
    assert (proof.total, proof.working_days) == (D("1340.00"), 5)
    page = demo_client.get(f"/verify/{code.lower()}").text
    assert "This proof was issued by Kaarigar Hisaab." in page
    assert "Sunita · Ahmedabad" in page and "₹1,340" in page and "Sunita ben" not in page
    assert "No proof with this code." in demo_client.get("/verify/KH-000000-000000").text
    assert "Aamdani pramaan (PDF)" in demo_client.get("/earnings").text


# --- Organiser view ---


def test_organiser_view_is_anonymous_and_k_limited(session: Session, demo: int) -> None:
    seed_samples(session, TODAY)
    seed_samples(session, TODAY)  # idempotent
    view = organiser_view(session)
    assert view.workers_sharing == 5
    items = {r.item: (r.workers, r.rate_min, r.rate_median, r.rate_max) for r in view.items}
    assert items == {
        "Aari embroidery": (4, D("2.50"), D("2.50"), D("2.75")),
        "Agarbatti": (3, D("0.45"), D("0.50"), D("0.50")),
        "Zari border": (3, D("3.50"), D("4.00"), D("4.00")),
    }
    contractors = {r.name: (r.workers, r.rate_cut_workers, r.unreturned_workers)
                   for r in view.contractors}  # fmt: skip
    assert contractors == {"Rameshbhai": (5, 3, 4), "Sethji": (3, 0, 0)}
    assert view.hidden_groups == 2  # Papad and Kantaben: only 2 workers each


@pytest.fixture
def org_code(monkeypatch: pytest.MonkeyPatch) -> str:
    settings = Settings(_env_file=None, secret_key="test-secret", organiser_code="sanstha")
    monkeypatch.setattr(phase7, "get_settings", lambda: settings)
    return "sanstha"


def test_organiser_pages(client: TestClient, org_code: str) -> None:
    assert "Sanstha ka code" in client.get("/organiser").text
    wrong = client.post("/organiser", data={"code": "nope"}, follow_redirects=False)
    assert wrong.headers["location"] == "/organiser?wrong=1"
    assert "Galat code." in client.get("/organiser?wrong=1").text
    client.post("/organiser", data={"code": org_code})
    html = client.get("/organiser").text
    assert "5 kaarigar baant rahi hain" in html and "Aari embroidery" in html
    assert "Bhaav: ₹2.50 - ₹2.75 (beech ₹2.50)" in html and "3 ka bhaav kata" in html
    assert "Sunita" not in html and "Sample" not in html and "Kantaben" not in html
    assert "ગુજરાતી" in html and "સંસ્થાનો દૃષ્ટિકોણ" in client.get("/organiser?lang=gu").text


def test_organiser_off_without_code(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(phase7, "get_settings", lambda: Settings(_env_file=None, organiser_code=""))
    assert client.get("/organiser").status_code == 404
    assert client.post("/organiser", data={"code": "x"}).status_code == 404


def test_health_and_new_routes_need_login(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    for path in ("/parchi", "/earnings/pramaan.pdf"):
        assert client.get(path, follow_redirects=False).headers["location"] == "/onboarding"


def test_old_demo_worker_gets_area_and_sharing(session: Session, demo: int) -> None:
    from app.models import Worker

    worker = session.get(Worker, demo)
    worker.area, worker.share_with_organiser = None, False
    session.add(worker)
    session.commit()
    again = seed_demo(session, today=TODAY)
    assert (again.area, again.share_with_organiser) == ("Ahmedabad", True)

"""P2 features: parchi photo audit, income proof PDF + public check, organiser view."""

import datetime as dt
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadSignature, URLSafeSerializer
from sqlmodel import select

from app.ai.extract import AIKeyMissing, ExtractionFailed
from app.ai.vision import IMAGE_TYPES, MAX_IMAGE_BYTES, ParchiReader, get_parchi_reader
from app.config import get_settings
from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.models import IncomeProof, VoiceLog, Worker
from app.services import pramaan
from app.services.ledger_view import load_ledgers
from app.services.organiser import organiser_view
from app.services.parchi import audit
from app.web import current_worker, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]
ReaderDep = Annotated[ParchiReader, Depends(get_parchi_reader)]
ORG_COOKIE = "kh_org"


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


# --- Parchi photo audit ---


def _parchi_page(request: Request, worker: Worker, session: DbSession, **extra) -> HTMLResponse:
    ledgers = load_ledgers(session, _wid(worker))
    contractors = [(x.id, x.contractor.name) for x in ledgers]
    return render(request, "pages/parchi.html", worker.language, nav="home",
                  contractors=contractors, **extra)  # fmt: skip


@router.get("/parchi", response_class=HTMLResponse)
def parchi_form(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    return _parchi_page(request, worker, session)


@router.post("/parchi", response_class=HTMLResponse)
def parchi_check(
    request: Request, worker: CurrentWorker, session: DbSession, reader: ReaderDep,
    photo: UploadFile, contractor_id: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    t = get_strings(worker.language)
    data = photo.file.read(MAX_IMAGE_BYTES + 1)
    if photo.content_type not in IMAGE_TYPES or not data or len(data) > MAX_IMAGE_BYTES:
        return _parchi_page(request, worker, session, error=t["parchi_bad_file"])
    ledgers = load_ledgers(session, _wid(worker))
    names = [x.contractor.name for x in ledgers]
    items = list(dict.fromkeys(b.item for x in ledgers for b in x.batches))
    try:
        parsed = reader(data, photo.content_type, names, items)
    except AIKeyMissing:
        return _parchi_page(request, worker, session, error=t["ai_key_missing"])
    except ExtractionFailed:
        return _parchi_page(request, worker, session, error=t["err_say_again"])
    # Audit trail keeps what was read, never the photo itself.
    session.add(VoiceLog(worker_id=_wid(worker), raw_text="[parchi photo]",
                         parsed_json=parsed.model_dump_json(), event_type="parchi"))  # fmt: skip
    session.commit()
    chosen = int(contractor_id) if contractor_id.isdigit() else None
    result = audit(parsed, ledgers, t, chosen)
    error = "" if result.readable else t["parchi_unreadable"]
    return _parchi_page(request, worker, session, result=result, error=error)


# --- Paper khata import (the photo goes to POST /compose/khata) ---


@router.get("/khata", response_class=HTMLResponse)
def khata_form(request: Request, worker: CurrentWorker) -> HTMLResponse:
    return render(request, "pages/khata.html", worker.language, nav="home")


# --- Aamdani Pramaan (income proof) ---


@router.get("/earnings/pramaan.pdf")
def income_proof(request: Request, worker: CurrentWorker, session: DbSession) -> Response:
    proof = pramaan.issue(session, worker, dt.date.today())
    verify_url = str(request.url_for("verify_proof", code=proof.code))
    pdf = pramaan.render(session, worker, proof, verify_url)
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="aamdani-pramaan-{proof.code}.pdf"'
    })  # fmt: skip


@router.get("/verify/{code}", response_class=HTMLResponse, name="verify_proof")
def verify_proof(request: Request, code: str, session: DbSession) -> HTMLResponse:
    """Public: a lender types the code from the PDF. Shows first name only."""
    proof = session.exec(select(IncomeProof).where(IncomeProof.code == code.upper())).first()
    worker = session.get(Worker, proof.worker_id) if proof else None
    first_name = worker.name.split()[0] if worker else ""
    return render(request, "pages/verify.html", "en", proof=proof, first_name=first_name,
                  area=worker.area if worker else None)  # fmt: skip


# --- Organiser view ---


def _org_serializer() -> URLSafeSerializer:
    return URLSafeSerializer(get_settings().secret_key, salt="organiser")


def _org_ok(request: Request, code: str) -> bool:
    try:
        return hmac.compare_digest(
            _org_serializer().loads(request.cookies.get(ORG_COOKIE, "")), code
        )
    except (BadSignature, TypeError):
        return False


@router.get("/organiser", response_class=HTMLResponse)
def organiser(
    request: Request, session: DbSession, lang: str = "hinglish", wrong: str = ""
) -> HTMLResponse:
    code = get_settings().organiser_code
    if not code:
        raise HTTPException(status_code=404)
    lang = lang if lang in {c for c, _ in LANGUAGES} else "hinglish"
    view = organiser_view(session) if _org_ok(request, code) else None
    return render(request, "pages/organiser.html", lang, view=view, languages=LANGUAGES,
                  wrong=bool(wrong))  # fmt: skip


@router.post("/organiser")
def organiser_login(code: Annotated[str, Form()] = "") -> RedirectResponse:
    expected = get_settings().organiser_code
    if not expected:
        raise HTTPException(status_code=404)
    if not hmac.compare_digest(code.strip(), expected):
        return RedirectResponse("/organiser?wrong=1", status_code=303)
    response = RedirectResponse("/organiser", status_code=303)
    response.set_cookie(ORG_COOKIE, _org_serializer().dumps(expected), max_age=12 * 3600,
                        httponly=True, samesite="lax",
                        secure=get_settings().app_env == "prod")  # fmt: skip
    return response

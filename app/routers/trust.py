"""Her side of the trust loop: send a Digital Parchi link, act on "I paid" claims."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.models import Worker, utcnow
from app.services import sharing, tokens
from app.services.confirm_view import build_confirm
from app.services.ledger_view import load_ledgers
from app.services.stack import PendingStack, Step
from app.services.statements import build_link_message, whatsapp_link
from app.web import current_worker, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]
LANG_CODES = {code for code, _ in LANGUAGES}


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


@router.post("/share/{contractor_id}/send")
def send_link(
    request: Request, contractor_id: int, worker: CurrentWorker, session: DbSession,
    lang: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    """The only place a public link is created: when she taps Send."""
    ledger = next((x for x in load_ledgers(session, _wid(worker)) if x.id == contractor_id), None)
    if ledger is None:
        raise HTTPException(status_code=404)
    lang = lang if lang in LANG_CODES else worker.language
    link = sharing.create_link(session, worker, ledger, lang, utcnow())
    url = str(request.url_for("public_parchi", public_id=link.public_id))
    text = build_link_message(ledger, worker.name, lang, url)
    return RedirectResponse(whatsapp_link(text, ledger.contractor.phone), status_code=303)


@router.post("/claims/{claim_id}/review", response_class=HTMLResponse)
def review_claim(
    request: Request, claim_id: int, worker: CurrentWorker, session: DbSession
) -> HTMLResponse:
    """Opens the usual payment confirm sheet; only "Haan, sahi hai" saves the payment."""
    pending = sharing.claim_pending(session, _wid(worker), claim_id)
    if pending is None:
        raise HTTPException(status_code=404)
    t = get_strings(worker.language)
    ledgers = load_ledgers(session, _wid(worker))
    token = tokens.sign_pending(PendingStack(log_id=pending.log_id, items=[pending]))
    view = build_confirm([Step(pending, ledgers)], t, worker.language, token, "")
    return render(request, "partials/confirm_sheet.html", worker.language, c=view)


@router.post("/claims/{claim_id}/dismiss")
def dismiss_claim(claim_id: int, worker: CurrentWorker, session: DbSession) -> RedirectResponse:
    sharing.dismiss_claim(session, _wid(worker), claim_id)
    return RedirectResponse("/", status_code=303)

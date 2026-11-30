"""Voice composer: sentence -> (ask-back | confirm sheet | notice) -> confirmed save.

Routes only move data between HTTP and services; every decision is in app/services.
"""

import datetime as dt
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from app.ai.extract import AIKeyMissing, ExtractionFailed, Extractor, get_extractor
from app.db import DbSession
from app.i18n import get_strings
from app.ledger.engine import LedgerError
from app.models import VoiceLog, Worker
from app.schemas import ParsedEvent
from app.services import compose, queries, sharing, tokens
from app.services.confirm_view import build_confirm
from app.services.events import AlreadySaved, apply
from app.services.ledger_view import ContractorLedger, load_ledgers
from app.web import current_worker, render

router = APIRouter(prefix="/compose")
CurrentWorker = Annotated[Worker, Depends(current_worker)]
ExtractorDep = Annotated[Extractor, Depends(get_extractor)]


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


def _notice(request: Request, worker: Worker, key: str, severity: str = "info") -> HTMLResponse:
    text = get_strings(worker.language)[key]
    return render(request, "partials/compose_notice.html", worker.language, text=text,
                  severity=severity)  # fmt: skip


def _record(session: DbSession, worker: Worker, text: str, event: ParsedEvent | None) -> int:
    """Audit trail: every transcript and parse is kept, confirmed or not."""
    log = VoiceLog(
        worker_id=_wid(worker), raw_text=text, event_type=event.event_type if event else None,
        parsed_json=event.model_dump_json() if event else None,
    )  # fmt: skip
    session.add(log)
    session.commit()
    assert log.id is not None
    return log.id


def _render_outcome(
    request: Request, worker: Worker, session: DbSession, draft: compose.Draft,
    ledgers: list[ContractorLedger],
) -> HTMLResponse:  # fmt: skip
    t, lang = get_strings(worker.language), worker.language
    if draft.event.event_type == "query":
        assert worker.id is not None
        reply = queries.answer(session, worker.id, draft.event, t, dt.date.today(), draft.text)
        return render(request, "partials/query_answer.html", lang, a=reply)
    match compose.resolve(draft, ledgers, t):
        case compose.Ask() as ask:
            return render(request, "partials/compose_ask.html", lang, ask=ask,
                          draft=tokens.sign_draft(draft))  # fmt: skip
        case compose.Ready(pending=pending):
            view = build_confirm(
                pending, ledgers, t, lang, tokens.sign_pending(pending), draft.text
            )
            return render(request, "partials/confirm_sheet.html", lang, c=view)
        case compose.Notice() as notice:
            return render(request, "partials/compose_notice.html", lang, text=notice.text,
                          severity=notice.severity)  # fmt: skip


@router.post("", response_class=HTMLResponse)
def submit(
    request: Request, worker: CurrentWorker, session: DbSession, extractor: ExtractorDep,
    text: Annotated[str, Form()] = "", draft: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    text = text.strip()
    if not text:
        return _notice(request, worker, "err_empty")
    previous = tokens.read_draft(draft) if draft else None
    # An answer typed after a question is read together with the original sentence.
    full = f"{previous.text}. {text}" if previous else text
    ledgers = load_ledgers(session, _wid(worker))
    names = [x.contractor.name for x in ledgers]
    items = list(dict.fromkeys(b.item for x in ledgers for b in x.batches))
    try:
        event = extractor(full, names, items)
    except AIKeyMissing:
        _record(session, worker, full, None)
        return _notice(request, worker, "ai_key_missing", "warning")
    except ExtractionFailed:
        _record(session, worker, full, None)
        return _notice(request, worker, "err_say_again", "warning")
    chosen = previous.contractor_id if previous else None
    new = compose.Draft(text=full, event=event, log_id=_record(session, worker, full, event),
                        contractor_id=chosen)  # fmt: skip
    return _render_outcome(request, worker, session, new, ledgers)


@router.post("/answer", response_class=HTMLResponse)
def answer(
    request: Request, worker: CurrentWorker, session: DbSession,
    draft: Annotated[str, Form()], field: Annotated[str, Form()], value: Annotated[str, Form()],
) -> HTMLResponse:  # fmt: skip
    current = tokens.read_draft(draft)
    if current is None:
        return _notice(request, worker, "err_expired", "warning")
    try:
        updated = compose.apply_answer(current, field, value)
    except ValueError as exc:
        raise HTTPException(status_code=400) from exc
    ledgers = load_ledgers(session, _wid(worker))
    return _render_outcome(request, worker, session, updated, ledgers)


@router.post("/confirm", response_class=HTMLResponse)
def confirm(
    request: Request, worker: CurrentWorker, session: DbSession,
    token: Annotated[str, Form()], deduction_agreed: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    pending = tokens.read_pending(token)
    if pending is None:
        return _notice(request, worker, "err_expired", "warning")
    try:
        apply(session, _wid(worker), pending, deduction_agreed == "yes", dt.date.today())
        sharing.settle_claim_for_log(session, pending.log_id)
    except AlreadySaved:
        pass  # a double tap: the first one already saved it
    except LedgerError:
        session.rollback()
        return _notice(request, worker, "err_save_failed", "warning")
    # Reload the page she is on so every number on it is fresh; the toast reads ?saved=1.
    path = urlparse(request.headers.get("HX-Current-URL", "/")).path
    path = path if path.startswith("/") and not path.startswith("//") else "/"
    return Response(status_code=204, headers={"HX-Redirect": f"{path}?saved=1"})

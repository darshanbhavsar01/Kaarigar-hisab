"""One batch on its own page, and her informal split of it with fellow workers.

Routes only move data between HTTP and app/services/split.py.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app import clock
from app.ai.extract import AIKeyMissing, ExtractionFailed, SplitExtractor, get_split_extractor
from app.db import DbSession
from app.i18n import get_strings
from app.ledger.engine import LedgerError
from app.models import VoiceLog, Worker
from app.services import split, tokens
from app.services.events import AlreadySaved
from app.services.ledger_view import load_ledgers
from app.web import current_worker, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]
SplitDep = Annotated[SplitExtractor, Depends(get_split_extractor)]


def _found(session: DbSession, worker: Worker, batch_id: int) -> split.Found:
    assert worker.id is not None
    found = split.find_batch(load_ledgers(session, worker.id), batch_id)
    if found is None:
        raise HTTPException(status_code=404)
    return found


@router.get("/batches/{batch_id}", response_class=HTMLResponse)
def batch(
    request: Request, batch_id: int, worker: CurrentWorker, session: DbSession
) -> HTMLResponse:
    view = split.batch_page(_found(session, worker, batch_id), get_strings(worker.language))
    return render(request, "pages/batch.html", worker.language, nav="contractors", b=view)


@router.get("/batches/{batch_id}/split", response_class=HTMLResponse)
def split_page(
    request: Request, batch_id: int, worker: CurrentWorker, session: DbSession
) -> HTMLResponse:
    found = _found(session, worker, batch_id)
    if found.ledger.kind != "contractor":
        raise HTTPException(status_code=404)
    view = split.batch_page(found, get_strings(worker.language))
    return render(request, "pages/split.html", worker.language, nav="contractors", b=view)


def _problem(request: Request, worker: Worker, problem: split.SplitProblem) -> HTMLResponse:
    return render(request, "partials/split_problem.html", worker.language, problem=problem)


@router.post("/batches/{batch_id}/split", response_class=HTMLResponse)
def split_said(
    request: Request, batch_id: int, worker: CurrentWorker, session: DbSession,
    extractor: SplitDep, text: Annotated[str, Form()] = "",
) -> HTMLResponse:  # fmt: skip
    """Her sentence -> the checked split on a confirm sheet, or one problem, spoken."""
    found, t = _found(session, worker, batch_id), get_strings(worker.language)
    text = " ".join(text.split())
    if not text or found.ledger.kind != "contractor":
        return _problem(request, worker, split.problem("split_err_empty", t))
    known = split.helper_names(load_ledgers(session, worker.id or 0))
    try:
        parsed = extractor(text, known)
    except AIKeyMissing:
        return _problem(request, worker, split.problem("ai_key_missing", t))
    except ExtractionFailed:
        return _problem(request, worker, split.problem("err_say_again", t))
    log = VoiceLog(worker_id=worker.id or 0, raw_text=text, parsed_json=parsed.model_dump_json(),
                   event_type="split", source="wispr")  # fmt: skip
    session.add(log)
    session.commit()
    outcome = split.review(parsed, found, log.id or 0, known, t)
    if isinstance(outcome, split.SplitProblem):
        return _problem(request, worker, outcome)
    return render(request, "partials/split_confirm.html", worker.language, r=outcome,
                  token=tokens.sign_split(outcome.plan), text=text)  # fmt: skip


@router.post("/batches/{batch_id}/split/confirm")
def split_confirm(
    request: Request, batch_id: int, worker: CurrentWorker, session: DbSession,
    token: Annotated[str, Form()],
) -> Response:  # fmt: skip
    t = get_strings(worker.language)
    plan = tokens.read_split(token)
    if plan is None or plan.batch_id != batch_id:
        return _problem(request, worker, split.problem("err_expired", t))
    try:
        split.save(session, worker.id or 0, plan, clock.today())
    except AlreadySaved:
        pass  # a double tap: the first one saved it
    except LedgerError:
        session.rollback()
        return _problem(request, worker, split.problem("split_err_changed", t))
    return Response(status_code=204, headers={"HX-Redirect": f"/batches/{batch_id}?saved=1"})


@router.post("/shares/{share_id}/paid")
def share_paid(share_id: int, worker: CurrentWorker, session: DbSession) -> RedirectResponse:
    try:
        batch_id = split.mark_paid(session, worker.id or 0, share_id, clock.today())
    except LedgerError as exc:
        raise HTTPException(status_code=404) from exc
    return RedirectResponse(f"/batches/{batch_id}", status_code=303)

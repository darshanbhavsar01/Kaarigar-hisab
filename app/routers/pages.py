"""Read-only screens: Home, Contractors, Contractor detail, Earnings, Settings."""

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.models import Worker
from app.seed import reset_demo
from app.services import ledger_view
from app.services.earnings import earnings_view
from app.web import current_worker, forget_worker, remember_worker, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


@router.get("/", response_class=HTMLResponse)
def home(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    t = get_strings(worker.language)
    view = ledger_view.home_view(session, _wid(worker), worker.name, t)
    return render(
        request, "pages/home.html", worker.language, nav="home", view=view, today=dt.date.today()
    )


@router.get("/contractors", response_class=HTMLResponse)
def contractors(
    request: Request, worker: CurrentWorker, session: DbSession, q: str = ""
) -> HTMLResponse:
    t = get_strings(worker.language)
    cards = ledger_view.contractor_cards(session, _wid(worker), t, q)
    # HTMX search swaps only the list; a normal visit gets the full page.
    template = (
        "partials/contractor_list.html"
        if "HX-Request" in request.headers
        else ("pages/contractors.html")
    )
    return render(request, template, worker.language, nav="contractors", cards=cards, q=q)


@router.get("/contractors/{contractor_id}", response_class=HTMLResponse)
def contractor_detail(
    request: Request, contractor_id: int, worker: CurrentWorker, session: DbSession
) -> HTMLResponse:
    t = get_strings(worker.language)
    detail = ledger_view.contractor_detail(session, _wid(worker), contractor_id, t)
    if detail is None:
        raise HTTPException(status_code=404)
    return render(
        request, "pages/contractor_detail.html", worker.language, nav="contractors", d=detail
    )


@router.get("/earnings", response_class=HTMLResponse)
def earnings(
    request: Request, worker: CurrentWorker, session: DbSession, period: str = "month"
) -> HTMLResponse:
    t = get_strings(worker.language)
    view = earnings_view(session, _wid(worker), period, t, dt.date.today())
    return render(request, "pages/earnings.html", worker.language, nav="earnings", e=view)


@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request, worker: CurrentWorker) -> HTMLResponse:
    return render(
        request, "pages/settings.html", worker.language, nav="settings",
        worker=worker, languages=LANGUAGES,
    )  # fmt: skip


@router.post("/settings/language")
def set_language(
    lang: Annotated[str, Form()], worker: CurrentWorker, session: DbSession
) -> RedirectResponse:
    if lang in {code for code, _ in LANGUAGES}:
        worker.language = lang
        session.add(worker)
        session.commit()
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/reset-demo")
def reset_demo_data(worker: CurrentWorker, session: DbSession) -> RedirectResponse:
    """Demo worker only: start a rehearsal from the seeded ledger again."""
    if not worker.is_demo:
        raise HTTPException(status_code=403)
    fresh = reset_demo(session)
    assert fresh.id is not None
    response = RedirectResponse("/", status_code=303)
    remember_worker(response, fresh.id)
    return response


@router.post("/settings/logout")
def logout() -> RedirectResponse:
    response = RedirectResponse("/onboarding", status_code=303)
    forget_worker(response)
    return response

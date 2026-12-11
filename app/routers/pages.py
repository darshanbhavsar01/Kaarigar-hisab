"""Read-only screens: Home, Contractors, Contractor detail, Earnings, Settings."""

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app import clock
from app.auth.phones import display_phone
from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.ledger.engine import ZERO
from app.models import Worker, utcnow
from app.seed import reset_demo
from app.services import (
    brief,
    contacts,
    dictionary,
    karkhana_view,
    ledger_view,
    names,
    sharing,
    trust_view,
    upi,
    vasooli,
)
from app.services.earnings import earnings_view
from app.web import current_worker, end_session, remember_worker, render

router = APIRouter()
CurrentWorker = Annotated[Worker, Depends(current_worker)]


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


@router.get("/", response_class=HTMLResponse)
def home(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    t, today = get_strings(worker.language), clock.today()
    trust = trust_view.home_trust(session, _wid(worker), t)
    ledgers = ledger_view.load_ledgers(session, _wid(worker))
    to_chase = len(vasooli.queue(session, worker, t, lambda pid: pid, utcnow()))
    common = {"nav": "home", "trust": trust, "today": today, "to_chase": to_chase}
    if worker.mode == "karkhana":
        response = _karkhana_home(request, worker, ledgers, t, today, common)
    else:
        mine = names.localized(ledgers, worker.language)
        shown = names.worker_name(worker, worker.language)
        view = ledger_view.home_view(session, _wid(worker), shown, t, mine)
        strip = brief.munim_strip(mine, view.alerts, t, today)
        # The strip speaks on her first tap of the day only if she turned that on
        # (Settings); the browser remembers the day it last spoke.
        response = render(request, "pages/home.html", worker.language, view=view, strip=strip,
                          autospeak=worker.munim_autospeak, **common)  # fmt: skip
    # The reply toast shows once; the reply stays in the list below.
    sharing.mark_replies_seen(session, trust.unseen)
    return response


def _karkhana_home(
    request: Request, worker: Worker, ledgers: list[ledger_view.ContractorLedger],
    t: dict[str, str], today: dt.date, common: dict,
) -> HTMLResponse:  # fmt: skip
    morning = brief.build(worker.mode, ledgers, t, today)
    autoplay = morning is not None and brief.should_autoplay(request.cookies.get(brief.COOKIE),
                                                             today)  # fmt: skip
    view = karkhana_view.karkhana_home(ledgers, worker.name, t, today)
    response = render(request, "pages/karkhana_home.html", worker.language, view=view,
                      brief=morning, autoplay=autoplay, **common)  # fmt: skip
    if autoplay:
        response.set_cookie(brief.COOKIE, today.isoformat(), max_age=2 * 86400, httponly=True,
                            samesite="lax")  # fmt: skip
    return response


ACTIVITY_LIMIT = 200  # a page she can scroll; older entries stay in the book


@router.get("/activity", response_class=HTMLResponse)
def activity(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    """Every entry, newest first; Home shows only the last few."""
    t, ledgers = get_strings(worker.language), ledger_view.load_ledgers(session, _wid(worker))
    if worker.mode == "karkhana":
        rows = karkhana_view.recent_activity(ledgers, t)
    else:
        rows = ledger_view.all_activity(ledgers, t)
    trust = trust_view.home_trust(session, _wid(worker), t)  # answers to links she sent
    return render(request, "pages/activity.html", worker.language, nav="home",
                  rows=rows[:ACTIVITY_LIMIT], trust=trust)  # fmt: skip


@router.get("/alerts", response_class=HTMLResponse)
def alerts(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    """Everything that needs her (or his) attention; Home shows the first two."""
    t, ledgers = get_strings(worker.language), ledger_view.load_ledgers(session, _wid(worker))
    if worker.mode == "karkhana":
        view = karkhana_view.karkhana_home(ledgers, worker.name, t, clock.today())
        return render(request, "pages/alerts.html", worker.language, nav="home", alerts=[],
                      orders=view.at_risk, materials=view.materials)  # fmt: skip
    return render(request, "pages/alerts.html", worker.language, nav="home",
                  alerts=ledger_view.all_alerts(ledgers, t), orders=[], materials=[])  # fmt: skip


@router.get("/more", response_class=HTMLResponse)
def more(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    """The tools that are not needed every day: photo import, parchi check, reminders."""
    t = get_strings(worker.language)
    to_chase = len(vasooli.queue(session, worker, t, lambda pid: pid, utcnow()))
    return render(request, "pages/more.html", worker.language, nav="home", to_chase=to_chase)


@router.get("/vasooli", response_class=HTMLResponse)
def vasooli_queue(request: Request, worker: CurrentWorker, session: DbSession) -> HTMLResponse:
    t = get_strings(worker.language)

    def url(public_id: str) -> str:
        return str(request.url_for("public_parchi", public_id=public_id))

    rows = vasooli.queue(session, worker, t, url, utcnow())
    return render(request, "pages/vasooli.html", worker.language, nav="home", rows=rows)


@router.get("/contractors", response_class=HTMLResponse)
def contractors(
    request: Request, worker: CurrentWorker, session: DbSession, q: str = "", kind: str = ""
) -> HTMLResponse:
    t = get_strings(worker.language)
    if worker.mode == "karkhana":
        return _people(request, worker, session, q, kind if kind == "buyer" else "karigar")
    cards = ledger_view.contractor_cards(session, _wid(worker), t, q)
    # HTMX search swaps only the list; a normal visit gets the full page.
    template = (
        "partials/contractor_list.html"
        if "HX-Request" in request.headers
        else ("pages/contractors.html")
    )
    return render(request, template, worker.language, nav="contractors", cards=cards, q=q)


def _people(
    request: Request, worker: Worker, session: DbSession, q: str, kind: str
) -> HTMLResponse:
    """Karkhana mode: his karigars (same cards as her contractors) or his buyers."""
    t = get_strings(worker.language)
    if kind == "buyer":
        ledgers = ledger_view.load_ledgers(session, _wid(worker))
        cards, buyers = [], karkhana_view.buyer_cards(ledgers, q)
    else:
        cards, buyers = ledger_view.contractor_cards(session, _wid(worker), t, q, "karigar"), []
    template = (
        "partials/contractor_list.html" if "HX-Request" in request.headers
        else "pages/contractors.html"
    )  # fmt: skip
    return render(request, template, worker.language, nav="contractors", cards=cards, q=q,
                  buyers=buyers, kind=kind, book="karkhana")  # fmt: skip


@router.get("/contractors/{contractor_id}", response_class=HTMLResponse)
def contractor_detail(
    request: Request, contractor_id: int, worker: CurrentWorker, session: DbSession,
    phone: str = "",
) -> HTMLResponse:  # fmt: skip
    t = get_strings(worker.language)
    detail = ledger_view.contractor_detail(session, _wid(worker), contractor_id, t)
    ledger = next(
        (x for x in ledger_view.load_ledgers(session, _wid(worker)) if x.id == contractor_id), None
    )
    if detail is None or ledger is None:
        raise HTTPException(status_code=404)
    phone_status = phone if phone in {"saved", "invalid"} else ""
    if ledger.kind == "buyer":
        return _buyer(request, worker, session, ledger, phone_status)
    trust = trust_view.contractor_trust(session, _wid(worker), ledger, t)
    return render(request, "pages/contractor_detail.html", worker.language, nav="contractors",
                  d=detail, trust=trust, book=worker.mode,
                  materials=karkhana_view.material_rows(ledger, t),
                  contact=ledger.contractor, phone_status=phone_status)  # fmt: skip


@router.post("/contractors/{contractor_id}/phone")
def set_contractor_phone(
    contractor_id: int, worker: CurrentWorker, session: DbSession,
    phone: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    ledger = next(
        (x for x in ledger_view.load_ledgers(session, _wid(worker)) if x.id == contractor_id), None
    )
    if ledger is None:
        raise HTTPException(status_code=404)
    status = contacts.set_phone(session, ledger.contractor, phone)
    return RedirectResponse(f"/contractors/{contractor_id}?phone={status}", status_code=303)


def _buyer(
    request: Request, worker: Worker, session: DbSession, ledger: ledger_view.ContractorLedger,
    phone_status: str,
) -> HTMLResponse:  # fmt: skip
    ledgers = ledger_view.load_ledgers(session, _wid(worker))
    orders = [
        o for o in karkhana_view.all_orders_any(ledgers, clock.today()) if o.buyer_id == ledger.id
    ]
    due = karkhana_view.buyer_dues(ledgers)[ledger.id]
    payments = sorted(ledger.payments, key=lambda p: (p.date, p.id or 0), reverse=True)
    # Paid more than ordered so far: show it as an advance, never as a negative due.
    advance = -due if due < 0 else None
    return render(request, "pages/buyer_detail.html", worker.language, nav="contractors",
                  buyer=ledger.contractor, orders=orders, due=max(due, ZERO), advance=advance,
                  payments=payments, contact=ledger.contractor,
                  phone_status=phone_status)  # fmt: skip


@router.get("/earnings", response_class=HTMLResponse)
def earnings(
    request: Request, worker: CurrentWorker, session: DbSession, period: str = "month"
) -> HTMLResponse:
    t = get_strings(worker.language)
    view = earnings_view(session, _wid(worker), period, t, clock.today())
    return render(request, "pages/earnings.html", worker.language, nav="earnings", e=view)


@router.get("/settings", response_class=HTMLResponse)
def settings(request: Request, worker: CurrentWorker, pin: str = "", upi: str = "") -> HTMLResponse:
    account = getattr(request.state, "account", None)
    return render(
        request, "pages/settings.html", worker.language, nav="settings",
        worker=worker, languages=LANGUAGES,
        login_phone=display_phone(account.phone) if account else "",
        pin_status=pin if pin in {"saved", "mismatch"} else "",
        upi_status=upi if upi in {"saved", "invalid"} else "",
    )  # fmt: skip


def _names_and_items(session: DbSession, worker: Worker) -> tuple[list[str], list[str]]:
    ledgers = ledger_view.load_ledgers(session, _wid(worker))
    names = [x.contractor.name for x in ledgers]
    items = list(dict.fromkeys(b.item for x in ledgers for b in x.batches))
    return names, items


def _csv(body: str, filename: str) -> Response:
    return Response(
        body, media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )  # fmt: skip


@router.get("/settings/dictionary.csv")
def dictionary_words(worker: CurrentWorker, session: DbSession) -> Response:
    names, items = _names_and_items(session, worker)
    return _csv(dictionary.to_csv(dictionary.words(names, items)), "kaarigar-words.csv")


@router.get("/settings/dictionary-corrections.csv")
def dictionary_corrections(worker: CurrentWorker, session: DbSession) -> Response:
    names, _ = _names_and_items(session, worker)
    rows = dictionary.corrections(names)
    return _csv(dictionary.to_csv(rows), "kaarigar-corrections.csv")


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
    fresh = reset_demo(session, mode=worker.mode)
    assert fresh.id is not None
    response = RedirectResponse("/", status_code=303)
    remember_worker(response, fresh.id)
    return response


@router.post("/settings/upi")
def set_upi(
    worker: CurrentWorker, session: DbSession, upi_id: Annotated[str, Form()] = ""
) -> RedirectResponse:
    value = upi_id.strip()
    if value and not upi.valid_vpa(value):
        return RedirectResponse("/settings?upi=invalid", status_code=303)
    worker.upi_id = value or None
    session.add(worker)
    session.commit()
    return RedirectResponse("/settings?upi=saved", status_code=303)


@router.post("/settings/munim-voice")
def set_munim_voice(
    worker: CurrentWorker, session: DbSession, on: Annotated[str, Form()] = ""
) -> RedirectResponse:
    """Whether the munim reads her dues aloud on her first tap of the day."""
    worker.munim_autospeak = on == "yes"
    session.add(worker)
    session.commit()
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/mode")
def set_mode(
    worker: CurrentWorker, session: DbSession, mode: Annotated[str, Form()],
    business_name: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    """Her own book (karigar) or a workshop owner's book (karkhana)."""
    if mode in {"karigar", "karkhana"}:
        worker.mode = mode
    worker.business_name = " ".join(business_name.split())[:60] or worker.business_name
    session.add(worker)
    session.commit()
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/organiser")
def set_organiser_sharing(
    worker: CurrentWorker, session: DbSession,
    share: Annotated[str, Form()] = "", area: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    """Opt in/out of the anonymous organiser view; off by default for every new worker."""
    worker.share_with_organiser = share == "on"
    worker.area = " ".join(area.split())[:40] or worker.area
    session.add(worker)
    session.commit()
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/logout")
def logout(request: Request, session: DbSession) -> RedirectResponse:
    response = RedirectResponse("/onboarding", status_code=303)
    end_session(request, response, session)
    return response

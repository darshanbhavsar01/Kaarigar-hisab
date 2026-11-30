"""Public Digital Parchi pages: no login, no cookie. Each form changes only the row of
the link in the URL, and is rate limited per visitor."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.models import utcnow
from app.services import sharing
from app.services.parchi_page import public_bill, public_parchi
from app.services.ratelimit import RateLimiter
from app.web import render

router = APIRouter(prefix="/p")
LANG_CODES = {code for code, _ in LANGUAGES}
limiter = RateLimiter(limit=10, window_s=600)
PRIVATE_HEADERS = {"X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}


def _lang(lang: str, fallback: str) -> str:
    return lang if lang in LANG_CODES else fallback


def _gone(request: Request, lang: str) -> HTMLResponse:
    response = render(request, "pages/public_gone.html", _lang(lang, "hinglish"))
    response.status_code = 404
    response.headers.update(PRIVATE_HEADERS)
    return response


def _check_rate(request: Request, public_id: str) -> None:
    client = request.client.host if request.client else "?"
    if not limiter.allow(f"{client}:{public_id}"):
        raise HTTPException(status_code=429)


@router.get("/{public_id}", response_class=HTMLResponse, name="public_parchi")
def view(request: Request, public_id: str, session: DbSession, lang: str = "") -> HTMLResponse:
    link = sharing.get_live(session, public_id, utcnow())
    if link is None:
        return _gone(request, lang)
    sharing.record_view(session, link, utcnow())
    lang = _lang(lang, link.lang)
    if link.kind == "bill":
        page, template = public_bill(session, link, get_strings(lang)), "pages/public_bill.html"
    else:
        page, template = public_parchi(session, link, get_strings(lang)), "pages/public_parchi.html"
    response = render(request, template, lang, p=page, public_id=public_id, languages=LANGUAGES,
                      reasons=sharing.REASONS)  # fmt: skip
    response.headers.update(PRIVATE_HEADERS)
    return response


@router.post("/{public_id}/respond")
def respond(
    request: Request, public_id: str, session: DbSession, answer: Annotated[str, Form()],
    reasons: Annotated[list[str] | None, Form()] = None, note: Annotated[str, Form()] = "",
    lang: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    _check_rate(request, public_id)
    link = sharing.get_live(session, public_id, utcnow())
    if link is None or answer not in {"agreed", "disputed"}:
        raise HTTPException(status_code=404)
    sharing.respond(session, link, answer == "agreed", reasons or [], note, utcnow())
    return RedirectResponse(f"/p/{public_id}?lang={_lang(lang, link.lang)}", status_code=303)


@router.post("/{public_id}/paid")
def paid(
    request: Request, public_id: str, session: DbSession,
    utr: Annotated[str, Form()] = "", lang: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    _check_rate(request, public_id)
    link = sharing.get_live(session, public_id, utcnow())
    if link is None:
        raise HTTPException(status_code=404)
    sharing.claim_payment(session, link, utr, utcnow())
    return RedirectResponse(f"/p/{public_id}?lang={_lang(lang, link.lang)}", status_code=303)

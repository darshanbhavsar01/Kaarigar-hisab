"""Onboarding: language, then phone login (app/routers/auth.py), then on the first login
her name and what she does. Also the one-tap demo, which needs no login."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.auth import accounts
from app.db import DbSession
from app.i18n import LANGUAGE_SPOKEN, LANGUAGES, get_strings, speech_strings
from app.models import Account
from app.seed import seed_demo, seed_karkhana_demo
from app.web import (
    current_account,
    drop_login,
    mark_unlocked,
    optional_account,
    remember_worker,
    render,
)

router = APIRouter(prefix="/onboarding")
LANG_CODES = {code for code, _ in LANGUAGES}
CurrentAccount = Annotated[Account, Depends(current_account)]


def _valid_lang(lang: str) -> str:
    return lang if lang in LANG_CODES else "hinglish"


@router.get("", response_class=HTMLResponse)
def choose_language(request: Request, session: DbSession) -> Response:
    account = optional_account(request, session)
    if account is not None:
        return RedirectResponse(accounts.home_path(account), status_code=303)
    titles = [get_strings(code)["choose_language"] for code, _ in LANGUAGES]
    return render(
        request, "pages/onboarding_language.html", "hinglish", languages=LANGUAGES, titles=titles,
        spoken=LANGUAGE_SPOKEN,
    )  # fmt: skip


@router.get("/name", response_class=HTMLResponse)
def enter_name(request: Request, account: CurrentAccount, lang: str = "") -> Response:
    if account.role:
        return RedirectResponse(accounts.home_path(account), status_code=303)
    lang = _valid_lang(lang or account.language)
    ts = speech_strings(get_strings(lang))  # the two spoken prompts, in the voice's language
    return render(request, "pages/onboarding_name.html", lang, kinds=list(accounts.PROFILE_KINDS),
                  say_name=ts["onb_hello"], say_sheth=ts["onb_sheth_prompt"])  # fmt: skip


@router.post("")
def create_profile(
    account: CurrentAccount, session: DbSession,
    lang: Annotated[str, Form()], name: Annotated[str, Form()],
    mode: Annotated[str, Form()] = "karigar", sheth: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    """First login only: her name, whether she keeps her own book, runs a karkhana, or
    receives hisaab from karigars (the contractor portal), and (optional) her sheth."""
    if account.role:
        return RedirectResponse(accounts.home_path(account), status_code=303)
    lang, name = _valid_lang(lang), accounts.clean_name(name)
    if not name:
        return RedirectResponse(f"/onboarding/name?lang={lang}", status_code=303)
    accounts.complete_profile(session, account, name, lang, mode, accounts.clean_name(sheth))
    return RedirectResponse(accounts.home_path(account), status_code=303)


@router.post("/demo")
def demo_login(
    request: Request, session: DbSession, who: Annotated[str, Form()] = "karigar"
) -> RedirectResponse:
    """Sunita ben's book, or Rameshbhai's karkhana (the same story from his side)."""
    worker = seed_karkhana_demo(session) if who == "karkhana" else seed_demo(session)
    assert worker.id is not None
    response = RedirectResponse("/", status_code=303)
    # A demo replaces any real login in this browser, so the demo book is what opens.
    drop_login(request, response, session)
    remember_worker(response, worker.id)
    # Everyone trying the demo shares this worker; a PIN one visitor set must not lock
    # out the next. It still locks after idle time or "Lock now" in that browser.
    mark_unlocked(response, worker.id)
    return response

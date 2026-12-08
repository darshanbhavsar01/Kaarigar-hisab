"""Phone + PIN login: number -> PIN (enter it, or choose one on sign-up) -> session.
Also logout."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.auth import accounts, pin_login
from app.auth import sessions as auth_sessions
from app.auth.phones import display_phone, normalise_phone
from app.config import get_settings
from app.db import DbSession
from app.i18n import LANGUAGES, Strings, get_strings
from app.models import Account, utcnow
from app.web import (
    COOKIE,
    end_session,
    legacy_worker,
    mark_unlocked,
    optional_account,
    render,
    start_session,
)

router = APIRouter()
LANG_CODES = {code for code, _ in LANGUAGES}
# Between "number" and "PIN": which number she typed. Short-lived and signed, so the PIN
# step cannot be pointed at another number without going through the number step.
LOGIN_COOKIE = "kh_login"
LOGIN_COOKIE_AGE = 10 * 60


def _lang(lang: str) -> str:
    return lang if lang in LANG_CODES else "hinglish"


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="login")


def _pending(request: Request) -> dict | None:
    try:
        data = _serializer().loads(request.cookies.get(LOGIN_COOKIE, ""), max_age=LOGIN_COOKIE_AGE)
    except BadData:
        return None
    return data if isinstance(data, dict) else None


def _phone_page(request: Request, lang: str, phone: str = "", error: str = "") -> HTMLResponse:
    return render(request, "pages/login_phone.html", lang, phone=phone, error=error)


def _pin_page(request: Request, pending: dict, signup: bool, error: str = "") -> HTMLResponse:
    return render(request, "pages/login_pin.html", pending["lang"], signup=signup, error=error,
                  phone=display_phone(pending["phone"]))  # fmt: skip


def _locked_message(t: Strings, seconds: int) -> str:
    if seconds >= 3600:
        return t["login_locked_h"].format(h=-(-seconds // 3600))
    return t["pin_locked"].format(m=-(-seconds // 60))


@router.get("/login", response_class=HTMLResponse)
def phone_form(request: Request, session: DbSession, lang: str = "") -> Response:
    account = optional_account(request, session)
    if account is not None:
        return RedirectResponse(accounts.home_path(account), status_code=303)
    return _phone_page(request, _lang(lang))


@router.post("/login", response_class=HTMLResponse)
def number_step(
    request: Request, phone: Annotated[str, Form()] = "", lang: Annotated[str, Form()] = ""
) -> Response:
    lang = _lang(lang)
    number = normalise_phone(phone)
    if number is None:
        return _phone_page(request, lang, phone, get_strings(lang)["login_bad_phone"])
    response = RedirectResponse("/login/pin", status_code=303)
    response.set_cookie(LOGIN_COOKIE, _serializer().dumps({"phone": number, "lang": lang}),
                        max_age=LOGIN_COOKIE_AGE, httponly=True, samesite="lax",
                        secure=get_settings().app_env == "prod")  # fmt: skip
    return response


@router.get("/login/pin", response_class=HTMLResponse)
def pin_form(request: Request, session: DbSession) -> Response:
    pending = _pending(request)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    account = accounts.by_phone(session, pending["phone"])
    signup = pin_login.needs_signup(account)
    if signup and accounts.is_admin_phone(pending["phone"]):
        t = get_strings(pending["lang"])
        return _phone_page(request, pending["lang"], error=t["login_admin_only"])
    return _pin_page(request, pending, signup)


def _logged_in(request: Request, session: DbSession, account: Account) -> Response:
    if account.status != "active":
        t = get_strings(account.language)
        return _phone_page(request, account.language, error=t["login_suspended"])
    token, row = auth_sessions.create(
        session, account, utcnow(), request.headers.get("user-agent", "")
    )
    response = RedirectResponse(accounts.home_path(account), status_code=303)
    start_session(response, token, int((row.expires_at - row.created_at).total_seconds()))
    response.delete_cookie(LOGIN_COOKIE)
    response.delete_cookie(COOKIE)  # a demo book left open in this browser is closed
    worker = accounts.worker_for(session, account)
    if worker is not None and worker.id is not None:
        mark_unlocked(response, worker.id)  # she just typed her PIN
    return response


def _sign_up(request: Request, session: DbSession, pending: dict, pin: str,
             confirm: str) -> Response:  # fmt: skip
    t = get_strings(pending["lang"])
    result = pin_login.sign_up(session, pending["phone"], pin, confirm, pending["lang"],
                               utcnow(), legacy_worker(request, session))  # fmt: skip
    if isinstance(result, pin_login.AdminOnly):
        return _phone_page(request, pending["lang"], error=t["login_admin_only"])
    if isinstance(result, pin_login.BadNewPin):
        return _pin_page(request, pending, True, t["pin_mismatch"])
    return _logged_in(request, session, result.account)


@router.post("/login/pin", response_class=HTMLResponse)
def pin_step(
    request: Request, session: DbSession,
    pin: Annotated[str, Form()] = "", confirm: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    pending = _pending(request)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    account = accounts.by_phone(session, pending["phone"])
    if account is None or pin_login.needs_signup(account):
        return _sign_up(request, session, pending, pin, confirm)
    t = get_strings(pending["lang"])
    result = pin_login.check(session, account, pin, utcnow())
    if isinstance(result, pin_login.WrongPin):
        return _pin_page(request, pending, False, t["pin_wrong"].format(n=result.tries_left))
    if isinstance(result, pin_login.Locked):
        return _pin_page(request, pending, False, _locked_message(t, result.seconds))
    return _logged_in(request, session, result.account)


@router.post("/logout")
def logout(request: Request, session: DbSession) -> RedirectResponse:
    response = RedirectResponse("/onboarding", status_code=303)
    end_session(request, response, session)
    return response

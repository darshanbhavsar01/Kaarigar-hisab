"""Phone login: number -> code by WhatsApp or SMS -> session. Also logout."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from itsdangerous import BadData, URLSafeTimedSerializer

from app.auth import accounts, otp
from app.auth import sessions as auth_sessions
from app.auth.phones import mask_phone, normalise_phone
from app.auth.providers import ConsoleOtp, OtpProvider, get_otp_provider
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
Provider = Annotated[OtpProvider, Depends(get_otp_provider)]
LANG_CODES = {code for code, _ in LANGUAGES}
# Between "send code" and "verify": which challenge, for which number. Short-lived and
# signed, so nobody can swap in another number's challenge.
OTP_COOKIE = "kh_otp"
OTP_COOKIE_AGE = 10 * 60


def _lang(lang: str) -> str:
    return lang if lang in LANG_CODES else "hinglish"


def _ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _otp_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="otp")


def _pending(request: Request) -> dict | None:
    try:
        data = _otp_serializer().loads(request.cookies.get(OTP_COOKIE, ""), max_age=OTP_COOKIE_AGE)
    except BadData:
        return None
    return data if isinstance(data, dict) else None


def _remember_pending(response: Response, challenge_id: int, phone: str, channel: str,
                      lang: str) -> None:  # fmt: skip
    value = _otp_serializer().dumps({"cid": challenge_id, "phone": phone, "channel": channel,
                                     "lang": lang})  # fmt: skip
    response.set_cookie(OTP_COOKIE, value, max_age=OTP_COOKIE_AGE, httponly=True,
                        samesite="lax", secure=get_settings().app_env == "prod")  # fmt: skip


def _wait_message(t: Strings, seconds: int) -> str:
    if seconds < 60:
        return t["login_wait_s"].format(s=seconds)
    return t["login_wait_m"].format(m=-(-seconds // 60))


def _send_error(t: Strings, result: otp.Wait | otp.Unavailable) -> str:
    return (
        _wait_message(t, result.seconds) if isinstance(result, otp.Wait) else t["login_unavailable"]
    )


def _phone_page(request: Request, lang: str, phone: str = "", error: str = "") -> HTMLResponse:
    return render(request, "pages/login_phone.html", lang, phone=phone, error=error,
                  channels=get_settings().otp_channel_list)  # fmt: skip


def _code_page(request: Request, pending: dict, provider: OtpProvider,
               error: str = "") -> HTMLResponse:  # fmt: skip
    settings = get_settings()
    # A local developer has no phone to receive the code: show it, but never on a server.
    dev_code = (
        provider.last_code.get(pending["phone"])
        if isinstance(provider, ConsoleOtp) and settings.app_env == "local" else None
    )  # fmt: skip
    others = [c for c in settings.otp_channel_list if c != pending["channel"]]
    return render(request, "pages/login_code.html", pending["lang"],
                  phone=mask_phone(pending["phone"]), channel=pending["channel"],
                  other_channels=others, error=error, dev_code=dev_code)  # fmt: skip


@router.get("/login", response_class=HTMLResponse)
def phone_form(request: Request, session: DbSession, lang: str = "") -> Response:
    account = optional_account(request, session)
    if account is not None:
        return RedirectResponse(accounts.home_path(account), status_code=303)
    return _phone_page(request, _lang(lang))


def _channel(channel: str) -> str:
    channels = get_settings().otp_channel_list
    return channel if channel in channels else channels[0]


def _send(request: Request, session: DbSession, provider: OtpProvider, phone: str, channel: str,
          lang: str) -> otp.Sent | otp.Wait | otp.Unavailable:  # fmt: skip
    return otp.start(session, provider, phone, channel, lang, _ip(request), utcnow())


def _to_code_page(result: otp.Sent, phone: str, channel: str, lang: str) -> RedirectResponse:
    response = RedirectResponse("/login/code", status_code=303)
    _remember_pending(response, result.challenge_id, phone, channel, lang)
    return response


@router.post("/login", response_class=HTMLResponse)
def send_code(
    request: Request, session: DbSession, provider: Provider,
    phone: Annotated[str, Form()] = "", channel: Annotated[str, Form()] = "",
    lang: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    lang, t = _lang(lang), get_strings(_lang(lang))
    number = normalise_phone(phone)
    if number is None:
        return _phone_page(request, lang, phone, t["login_bad_phone"])
    channel = _channel(channel)
    result = _send(request, session, provider, number, channel, lang)
    if not isinstance(result, otp.Sent):
        return _phone_page(request, lang, phone, _send_error(t, result))
    return _to_code_page(result, number, channel, lang)


@router.get("/login/code", response_class=HTMLResponse)
def code_form(request: Request, provider: Provider) -> Response:
    pending = _pending(request)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    return _code_page(request, pending, provider)


@router.post("/login/resend", response_class=HTMLResponse)
def resend(
    request: Request, session: DbSession, provider: Provider,
    channel: Annotated[str, Form()] = "",
) -> Response:  # fmt: skip
    pending = _pending(request)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    channel = _channel(channel or pending["channel"])
    result = _send(request, session, provider, pending["phone"], channel, pending["lang"])
    if not isinstance(result, otp.Sent):
        return _code_page(
            request, pending, provider, _send_error(get_strings(pending["lang"]), result)
        )
    return _to_code_page(result, pending["phone"], channel, pending["lang"])


def _logged_in(request: Request, session: DbSession, account: Account) -> RedirectResponse:
    token, row = auth_sessions.create(
        session, account, utcnow(), request.headers.get("user-agent", "")
    )
    response = RedirectResponse(accounts.home_path(account), status_code=303)
    start_session(response, token, int((row.expires_at - row.created_at).total_seconds()))
    response.delete_cookie(OTP_COOKIE)
    response.delete_cookie(COOKIE)  # a demo book left open in this browser is closed
    worker = accounts.worker_for(session, account)
    if worker is not None and worker.id is not None:
        mark_unlocked(response, worker.id)  # she just proved it is her phone
    return response


@router.post("/login/code", response_class=HTMLResponse)
def verify_code(
    request: Request, session: DbSession, provider: Provider, code: Annotated[str, Form()] = ""
) -> Response:
    pending = _pending(request)
    if pending is None:
        return RedirectResponse("/login", status_code=303)
    t = get_strings(pending["lang"])
    result = otp.verify(session, provider, pending["cid"], code, utcnow())
    if isinstance(result, otp.Wrong):
        return _code_page(
            request, pending, provider, t["login_code_wrong"].format(n=result.tries_left)
        )
    if isinstance(result, otp.Expired):
        return _code_page(request, pending, provider, t["login_code_expired"])
    if isinstance(result, otp.Unavailable):
        return _code_page(request, pending, provider, t["login_unavailable"])
    legacy = legacy_worker(request, session)
    account = accounts.login(session, result.phone, pending["lang"], utcnow(), legacy)
    if account.status != "active":
        return _phone_page(request, pending["lang"], error=t["login_suspended"])
    return _logged_in(request, session, account)


@router.post("/logout")
def logout(request: Request, session: DbSession) -> RedirectResponse:
    response = RedirectResponse("/onboarding", status_code=303)
    end_session(request, response, session)
    return response

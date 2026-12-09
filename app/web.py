"""Templates, display filters and the signed "who is using the app" cookie."""

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from itsdangerous import BadData, BadSignature, URLSafeSerializer, URLSafeTimedSerializer

from app.auth import accounts
from app.auth import sessions as auth_sessions
from app.auth.phones import display_phone
from app.config import get_settings
from app.db import DbSession
from app.i18n import HTML_LANG, LANGUAGES, format_date, get_strings, speech_lang
from app.i18n.numbers import format_inr, format_percent
from app.models import Account, Worker, utcnow

APP_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["inr"] = format_inr
templates.env.filters["fdate"] = format_date


def _pct(ratio: Decimal | None) -> str:
    return "–" if ratio is None else format_percent(ratio)  # noqa: RUF001 (dash = no data)


templates.env.filters["pct"] = _pct

# India has one time zone and no daylight saving, so a fixed offset is exact.
IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")


def _ist(moment: dt.datetime | None) -> str:
    """Admin screens: "06 Dec 2026, 14:05" in Indian time."""
    return "" if moment is None else moment.astimezone(IST).strftime("%d %b %Y, %H:%M")


templates.env.filters["ist"] = _ist


def tts_key(text: str, lang: str) -> str:
    """Signed key for /tts so the audio URL carries its own text (works on any instance)."""
    return URLSafeSerializer(get_settings().secret_key, salt="tts").dumps([text, lang])


def read_tts_key(key: str) -> tuple[str, str] | None:
    try:
        text, lang = URLSafeSerializer(get_settings().secret_key, salt="tts").loads(key)
    except (BadSignature, ValueError, TypeError):
        return None
    return str(text), str(lang)


def ai_ready() -> bool:
    return get_settings().ai_ready


def voice_ready() -> bool:
    return get_settings().voice_ready


def in_app_mic() -> bool:
    return get_settings().in_app_mic


templates.env.globals["tts_key"] = tts_key
# Read per render, so a fresh no-key run shows "key not set" instead of broken buttons.
templates.env.globals["ai_ready"] = ai_ready
templates.env.globals["voice_ready"] = voice_ready
templates.env.globals["in_app_mic"] = in_app_mic
templates.env.globals["speech_lang"] = speech_lang
templates.env.globals["display_phone"] = display_phone
# "Wispr Flow · ગુજરાતી" on the Listening screen: each language in its own script.
templates.env.globals["language_name"] = lambda code: dict(LANGUAGES).get(code, code)

# Demo books only (and books made before phone login, until they log in once).
COOKIE = "kh_worker"
SESSION_COOKIE = "kh_session"
UNLOCK_COOKIE = "kh_unlock"
ONE_YEAR = 365 * 24 * 3600
# With a PIN set, the app locks itself after this long without use (shared phones).
UNLOCK_IDLE_S = 30 * 60


class NeedsOnboarding(Exception):
    """Nobody logged in (and no demo book); the app redirects to onboarding."""


class NeedsUnlock(Exception):
    """The worker has a PIN and this browser has not entered it recently."""


class WrongPortal(Exception):
    """Logged in, but this page belongs to another role (or the profile is unfinished)."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


def _secure() -> bool:
    return get_settings().app_env == "prod"


def start_session(response: Response, token: str, max_age: int) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True,
                        samesite="lax", secure=_secure())  # fmt: skip


def drop_login(request: Request, response: Response, session: DbSession) -> None:
    """The server forgets this browser's session and the browser drops its cookie."""
    token = request.cookies.get(SESSION_COOKIE, "")
    if token:
        auth_sessions.revoke(session, token, utcnow())
        response.delete_cookie(SESSION_COOKIE)


def end_session(request: Request, response: Response, session: DbSession) -> None:
    """Logout: no session, no demo book, no unlock left in this browser."""
    drop_login(request, response, session)
    for name in (COOKIE, UNLOCK_COOKIE):
        response.delete_cookie(name)


def optional_account(request: Request, session: DbSession) -> Account | None:
    """The logged-in account, looked up once per request."""
    if not hasattr(request.state, "account"):
        found = auth_sessions.lookup(session, request.cookies.get(SESSION_COOKIE, ""), utcnow())
        request.state.account = found[1] if found else None
        request.state.session_token_hash = found[0].token_hash if found else ""
    return request.state.account


def current_account(request: Request, session: DbSession) -> Account:
    account = optional_account(request, session)
    if account is None:
        raise NeedsOnboarding
    return account


def legacy_worker(request: Request, session: DbSession) -> Worker | None:
    """The book named by the old worker cookie, if any (demo, or made before phone login)."""
    try:
        worker_id = _serializer().loads(request.cookies.get(COOKIE, ""))
    except BadSignature:
        return None
    return session.get(Worker, worker_id) if isinstance(worker_id, int) else None


def _serializer() -> URLSafeSerializer:
    return URLSafeSerializer(get_settings().secret_key, salt="worker")


def remember_worker(response: Response, worker_id: int) -> None:
    response.set_cookie(
        COOKIE,
        _serializer().dumps(worker_id),
        max_age=ONE_YEAR,
        httponly=True,
        samesite="lax",
        secure=get_settings().app_env == "prod",
    )


def _unlock_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_settings().secret_key, salt="unlock")


def mark_unlocked(response: Response, worker_id: int) -> None:
    response.set_cookie(
        UNLOCK_COOKIE, _unlock_serializer().dumps(worker_id), max_age=UNLOCK_IDLE_S,
        httponly=True, samesite="lax", secure=get_settings().app_env == "prod",
    )  # fmt: skip


def lock(response: Response) -> None:
    response.delete_cookie(UNLOCK_COOKIE)


def unlocked_worker_id(request: Request) -> int | None:
    """Worker id from a fresh unlock cookie (signed, at most UNLOCK_IDLE_S old)."""
    try:
        value = _unlock_serializer().loads(
            request.cookies.get(UNLOCK_COOKIE, ""), max_age=UNLOCK_IDLE_S
        )
    except BadData:
        return None
    return value if isinstance(value, int) else None


def cookie_worker(request: Request, session: DbSession) -> Worker:
    """Whose book this browser opens (no PIN check; the unlock screen uses it).
    A logged-in worker gets her own book; without a login only a demo book opens."""
    account = optional_account(request, session)
    if account is not None:
        worker = accounts.worker_for(session, account) if account.role == "worker" else None
        if worker is None:
            raise WrongPortal(accounts.home_path(account))
        return worker
    worker = legacy_worker(request, session)
    if worker is None or not worker.is_demo:
        raise NeedsOnboarding
    return worker


def current_worker(request: Request, session: DbSession) -> Worker:
    """The worker, and only if her PIN (when set) was entered in the last 30 minutes."""
    worker = cookie_worker(request, session)
    if worker.pin_hash and unlocked_worker_id(request) != worker.id:
        raise NeedsUnlock
    # The nav reads this to show his tabs (orders, karigars) instead of hers.
    request.state.mode = worker.mode
    return worker


def render(
    request: Request, template: str, lang: str, nav: str | None = None, **context: Any
) -> HTMLResponse:
    """Render with the shared context every page needs (strings, language, active tab)."""
    return templates.TemplateResponse(
        request,
        template,
        {"t": get_strings(lang), "lang": lang, "html_lang": HTML_LANG[lang], "nav": nav, **context},
    )

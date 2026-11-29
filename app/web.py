"""Templates, display filters and the signed "who is using the app" cookie."""

from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeSerializer

from app.config import get_settings
from app.db import DbSession
from app.i18n import HTML_LANG, format_date, get_strings, speech_lang
from app.i18n.numbers import format_inr, format_percent
from app.models import Worker

APP_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["inr"] = format_inr
templates.env.filters["fdate"] = format_date


def _pct(ratio: Decimal | None) -> str:
    return "–" if ratio is None else format_percent(ratio)  # noqa: RUF001 (dash = no data)


templates.env.filters["pct"] = _pct


def tts_key(text: str, lang: str) -> str:
    """Signed key for /tts so the audio URL carries its own text (works on any instance)."""
    return URLSafeSerializer(get_settings().secret_key, salt="tts").dumps([text, lang])


def read_tts_key(key: str) -> tuple[str, str] | None:
    try:
        text, lang = URLSafeSerializer(get_settings().secret_key, salt="tts").loads(key)
    except (BadSignature, ValueError, TypeError):
        return None
    return str(text), str(lang)


templates.env.globals["tts_key"] = tts_key
templates.env.globals["speech_lang"] = speech_lang

COOKIE = "kh_worker"
ONE_YEAR = 365 * 24 * 3600


class NeedsOnboarding(Exception):
    """No valid worker cookie; the app redirects to onboarding."""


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


def forget_worker(response: Response) -> None:
    response.delete_cookie(COOKIE)


def current_worker(request: Request, session: DbSession) -> Worker:
    try:
        worker_id = _serializer().loads(request.cookies.get(COOKIE, ""))
    except BadSignature:
        raise NeedsOnboarding from None
    worker = session.get(Worker, worker_id)
    if worker is None:
        raise NeedsOnboarding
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

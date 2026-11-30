"""Two-step onboarding (language, then name) and the one-tap demo login."""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.db import DbSession
from app.i18n import LANGUAGES, get_strings
from app.models import Worker
from app.seed import seed_demo, seed_karkhana_demo
from app.web import mark_unlocked, remember_worker, render

router = APIRouter(prefix="/onboarding")
LANG_CODES = {code for code, _ in LANGUAGES}
MAX_NAME = 60


def _valid_lang(lang: str) -> str:
    return lang if lang in LANG_CODES else "hinglish"


@router.get("", response_class=HTMLResponse)
def choose_language(request: Request) -> HTMLResponse:
    titles = [get_strings(code)["choose_language"] for code, _ in LANGUAGES]
    return render(
        request, "pages/onboarding_language.html", "hinglish", languages=LANGUAGES, titles=titles
    )


@router.get("/name", response_class=HTMLResponse)
def enter_name(request: Request, lang: str = "hinglish") -> HTMLResponse:
    return render(request, "pages/onboarding_name.html", _valid_lang(lang))


@router.post("")
def create_worker(
    lang: Annotated[str, Form()],
    name: Annotated[str, Form()],
    session: DbSession,
    mode: Annotated[str, Form()] = "karigar",
) -> RedirectResponse:
    lang, name = _valid_lang(lang), " ".join(name.split())[:MAX_NAME]
    if not name:
        return RedirectResponse(f"/onboarding/name?lang={lang}", status_code=303)
    worker = Worker(name=name, language=lang, mode="karkhana" if mode == "karkhana" else "karigar")
    session.add(worker)
    session.commit()
    assert worker.id is not None
    response = RedirectResponse("/", status_code=303)
    remember_worker(response, worker.id)
    return response


@router.post("/demo")
def demo_login(session: DbSession, who: Annotated[str, Form()] = "karigar") -> RedirectResponse:
    """Sunita ben's book, or Rameshbhai's karkhana (the same story from his side)."""
    worker = seed_karkhana_demo(session) if who == "karkhana" else seed_demo(session)
    assert worker.id is not None
    response = RedirectResponse("/", status_code=303)
    remember_worker(response, worker.id)
    # Everyone trying the demo shares this worker; a PIN one visitor set must not lock
    # out the next. It still locks after idle time or "Lock now" in that browser.
    mark_unlocked(response, worker.id)
    return response

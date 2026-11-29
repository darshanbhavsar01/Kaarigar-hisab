"""PIN lock for shared phones: the unlock screen and setting / removing the PIN."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.db import DbSession
from app.i18n import get_strings
from app.models import Worker
from app.services import pin as pins
from app.web import cookie_worker, current_worker, lock, mark_unlocked, render

router = APIRouter()
CookieWorker = Annotated[Worker, Depends(cookie_worker)]
CurrentWorker = Annotated[Worker, Depends(current_worker)]


def _wid(worker: Worker) -> int:
    assert worker.id is not None
    return worker.id


def _unlock_page(request: Request, worker: Worker, error: str = "") -> HTMLResponse:
    return render(request, "pages/unlock.html", worker.language, worker=worker, error=error)


@router.get("/unlock", response_class=HTMLResponse)
def unlock_form(request: Request, worker: CookieWorker) -> Response:
    if not worker.pin_hash:
        return RedirectResponse("/", status_code=303)
    return _unlock_page(request, worker)


@router.post("/unlock", response_class=HTMLResponse)
def unlock(request: Request, worker: CookieWorker, pin: Annotated[str, Form()] = "") -> Response:
    if not worker.pin_hash:
        return RedirectResponse("/", status_code=303)
    t = get_strings(worker.language)
    result = pins.guard.check(_wid(worker), pin, worker.pin_hash)
    if result is None:
        minutes = -(-pins.guard.seconds_locked(_wid(worker)) // 60)
        return _unlock_page(request, worker, t["pin_locked"].format(m=minutes))
    if result is False:
        left = pins.guard.tries_left(_wid(worker))
        message = (
            t["pin_wrong"].format(n=left)
            if left < pins.MAX_ATTEMPTS
            else (t["pin_locked"].format(m=pins.LOCKOUT_S // 60))
        )
        return _unlock_page(request, worker, message)
    response = RedirectResponse("/", status_code=303)
    mark_unlocked(response, _wid(worker))
    return response


@router.post("/settings/pin")
def set_pin(
    worker: CurrentWorker, session: DbSession,
    pin: Annotated[str, Form()] = "", confirm: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    if not pins.valid_pin(pin) or pin != confirm:
        return RedirectResponse("/settings?pin=mismatch", status_code=303)
    worker.pin_hash = pins.hash_pin(pin)
    session.add(worker)
    session.commit()
    response = RedirectResponse("/settings?pin=saved", status_code=303)
    mark_unlocked(response, _wid(worker))  # she just typed it: don't lock her out now
    return response


@router.post("/settings/pin/remove")
def remove_pin(worker: CurrentWorker, session: DbSession) -> RedirectResponse:
    worker.pin_hash = None
    session.add(worker)
    session.commit()
    return RedirectResponse("/settings", status_code=303)


@router.post("/settings/lock")
def lock_now(worker: CurrentWorker) -> RedirectResponse:
    response = RedirectResponse("/unlock", status_code=303)
    lock(response)
    return response

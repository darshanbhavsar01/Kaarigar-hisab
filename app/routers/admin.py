"""Admin portal (/admin): accounts, their usage counts, suspend / reactivate, end
sessions, and the audit log. Only numbers in ADMIN_PHONES get in; everyone else gets a
plain 404 so the portal's existence is not advertised."""

import hashlib
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import accounts
from app.auth import admin as admin_actions
from app.config import get_settings
from app.db import DbSession
from app.models import Account, utcnow
from app.services import admin_view
from app.web import current_account, render

router = APIRouter(prefix="/admin")
NO_STORE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}


def current_admin(request: Request, session: DbSession) -> Account:
    account = current_account(request, session)
    if not accounts.is_admin(account):
        raise HTTPException(status_code=404)
    return account


Admin = Annotated[Account, Depends(current_admin)]


def csrf_token(request: Request) -> str:
    """Tied to this login: a form from another site cannot carry it."""
    key = get_settings().secret_key.encode()
    base = f"csrf:{request.state.session_token_hash}".encode()
    return hmac.new(key, base, hashlib.sha256).hexdigest()


def _check_csrf(request: Request, token: str) -> None:
    if not hmac.compare_digest(token, csrf_token(request)):
        raise HTTPException(status_code=403)


def _page(request: Request, template: str, admin: Account, **context) -> HTMLResponse:
    response = render(request, template, "en", admin=admin, csrf=csrf_token(request), **context)
    response.headers.update(NO_STORE)
    return response


@router.get("", response_class=HTMLResponse)
def dashboard(request: Request, admin: Admin, session: DbSession, q: str = "") -> HTMLResponse:
    return _page(request, "admin/dashboard.html", admin, q=q,
                 overview=admin_view.overview(session, utcnow()),
                 rows=admin_view.search(session, q))  # fmt: skip


@router.get("/accounts/{account_id}", response_class=HTMLResponse)
def account(request: Request, account_id: int, admin: Admin, session: DbSession) -> HTMLResponse:
    detail = admin_view.account_detail(session, account_id, utcnow())
    if detail is None:
        raise HTTPException(status_code=404)
    admin_actions.record(session, admin, "view_account", account_id, utcnow())
    return _page(request, "admin/account.html", admin, d=detail)


def _target(session: DbSession, account_id: int) -> Account:
    target = session.get(Account, account_id)
    if target is None:
        raise HTTPException(status_code=404)
    return target


@router.post("/accounts/{account_id}/status")
def set_status(
    request: Request, account_id: int, admin: Admin, session: DbSession,
    status: Annotated[str, Form()], csrf: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    _check_csrf(request, csrf)
    admin_actions.set_status(session, admin, _target(session, account_id), status, utcnow())
    return RedirectResponse(f"/admin/accounts/{account_id}", status_code=303)


@router.post("/accounts/{account_id}/revoke-sessions")
def revoke_sessions(
    request: Request, account_id: int, admin: Admin, session: DbSession,
    csrf: Annotated[str, Form()] = "",
) -> RedirectResponse:  # fmt: skip
    _check_csrf(request, csrf)
    admin_actions.revoke_sessions(session, admin, _target(session, account_id), utcnow())
    return RedirectResponse(f"/admin/accounts/{account_id}", status_code=303)


@router.get("/audit", response_class=HTMLResponse)
def audit(request: Request, admin: Admin, session: DbSession) -> HTMLResponse:
    return _page(request, "admin/audit.html", admin, entries=admin_view.recent_audit(session))

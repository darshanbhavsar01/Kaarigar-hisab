"""The contractor portal (/c): a seth or buyer logs in with his number and sees every
hisaab a karigar sent to that number. Each row opens the same /p page as the WhatsApp
link, where he listens, agrees or marks a difference, and pays."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import accounts
from app.auth.phones import display_phone
from app.db import DbSession
from app.i18n import LANGUAGES
from app.models import Account, utcnow
from app.services.portal_view import portal_rows
from app.web import WrongPortal, current_account, render

router = APIRouter(prefix="/c")
LANG_CODES = {code for code, _ in LANGUAGES}


def current_contractor(request: Request, session: DbSession) -> Account:
    account = current_account(request, session)
    if account.role != "contractor":
        raise WrongPortal(accounts.home_path(account))
    return account


Contractor = Annotated[Account, Depends(current_contractor)]


@router.get("", response_class=HTMLResponse)
def home(request: Request, account: Contractor, session: DbSession) -> HTMLResponse:
    rows = portal_rows(session, account.phone, utcnow())
    return render(request, "pages/portal_home.html", account.language, account=account,
                  phone=display_phone(account.phone), rows=rows,
                  languages=LANGUAGES)  # fmt: skip


@router.post("/language")
def set_language(
    account: Contractor, session: DbSession, lang: Annotated[str, Form()]
) -> RedirectResponse:
    if lang in LANG_CODES:
        account.language = lang
        session.add(account)
        session.commit()
    return RedirectResponse("/c", status_code=303)

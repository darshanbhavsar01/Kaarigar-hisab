"""Accounts: creating one at sign-up, the profile step, roles and where each role lands.
One phone has exactly one role for now (worker, contractor or admin)."""

import datetime as dt

from sqlmodel import Session, select

from app.config import get_settings
from app.models import Account, Contractor, Worker

MAX_NAME = 60
# Profile choice -> (account role, book mode). Karigar and karkhana are both a Worker book.
PROFILE_KINDS: dict[str, tuple[str, str | None]] = {
    "karigar": ("worker", "karigar"),
    "karkhana": ("worker", "karkhana"),
    "contractor": ("contractor", None),
}
HOME = {"worker": "/", "contractor": "/c", "admin": "/admin"}


def by_phone(session: Session, phone: str) -> Account | None:
    return session.exec(select(Account).where(Account.phone == phone)).first()


def is_admin(account: Account) -> bool:
    """Admin needs both the role and the number still being in ADMIN_PHONES."""
    return account.role == "admin" and account.phone in get_settings().admin_phone_set


def home_path(account: Account) -> str:
    if not account.role:
        return f"/onboarding/name?lang={account.language}"
    return HOME.get(account.role, "/onboarding")


def worker_for(session: Session, account: Account) -> Worker | None:
    return session.exec(select(Worker).where(Worker.account_id == account.id)).first()


def _adopt(account: Account, legacy: Worker | None) -> None:
    """A book made before phone login (cookie only) becomes this number's book, once."""
    if legacy is None or legacy.is_demo or legacy.is_sample or legacy.account_id is not None:
        return
    legacy.account_id = account.id
    account.role, account.name, account.language = "worker", legacy.name, legacy.language


def is_admin_phone(phone: str) -> bool:
    return phone in get_settings().admin_phone_set


def create(
    session: Session, phone: str, lang: str, now: dt.datetime, legacy: Worker | None = None
) -> Account:
    """A new account (not yet committed). An ADMIN_PHONES number becomes admin."""
    role = "admin" if is_admin_phone(phone) else ""
    account = Account(phone=phone, role=role, language=lang, consent_at=now, created_at=now)
    session.add(account)
    session.flush()
    if not role:
        _adopt(account, legacy)
    return account


def clean_name(name: str) -> str:
    return " ".join(name.split())[:MAX_NAME]


def complete_profile(
    session: Session, account: Account, name: str, lang: str, kind: str, sheth: str = ""
) -> None:
    """The step after the first login: her name and what she does. A worker gets a book;
    a karigar who said her sheth's name gets him as her first contractor, kept as said
    (Gujarati or Devanagari script stays as it is)."""
    role, mode = PROFILE_KINDS.get(kind, PROFILE_KINDS["karigar"])
    account.name, account.language, account.role = name, lang, role
    session.add(account)
    if mode is not None:
        worker = Worker(account_id=account.id, name=name, language=lang, mode=mode)
        session.add(worker)
        session.flush()
        if mode == "karigar" and sheth and worker.id is not None:
            session.add(Contractor(worker_id=worker.id, name=sheth))
    session.commit()

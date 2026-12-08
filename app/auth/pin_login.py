"""Sign up and log in with a phone number and a 4-digit PIN.

A 4-digit PIN has only 10,000 values, so wrong tries are capped per account: after
FAILS_PER_LOCK wrong PINs the account is locked for SHORT_LOCK, and after LONG_LOCK_AFTER
wrong PINs in a row for LONG_LOCK. That leaves a guesser about 5 tries a day. The count
lives on the Account row, so it holds across restarts and Cloud Run instances.

The number is not verified (no SMS / WhatsApp code yet), so ADMIN_PHONES numbers cannot
sign up from the web: their PIN is set on the server (`python -m app.auth.set_pin`).
"""

import datetime as dt
from dataclasses import dataclass

from sqlmodel import Session

from app.auth import accounts
from app.models import Account, Worker
from app.services.pin import hash_pin, valid_pin, verify_pin

FAILS_PER_LOCK = 5
SHORT_LOCK = dt.timedelta(minutes=15)
LONG_LOCK_AFTER = 10
LONG_LOCK = dt.timedelta(hours=24)


@dataclass(frozen=True)
class LoggedIn:
    account: Account


@dataclass(frozen=True)
class WrongPin:
    tries_left: int


@dataclass(frozen=True)
class Locked:
    seconds: int


@dataclass(frozen=True)
class BadNewPin:
    """Sign-up: not 4 digits, or the two entries differ."""


@dataclass(frozen=True)
class AdminOnly:
    """Admin numbers get their PIN on the server, never from the web."""


def needs_signup(account: Account | None) -> bool:
    return account is None or account.pin_hash is None


def seconds_locked(account: Account, now: dt.datetime) -> int:
    if account.pin_locked_until is None or account.pin_locked_until <= now:
        return 0
    return int((account.pin_locked_until - now).total_seconds()) + 1


def _record_failure(account: Account, now: dt.datetime) -> WrongPin | Locked:
    account.pin_failures += 1
    if account.pin_failures % FAILS_PER_LOCK:
        return WrongPin(FAILS_PER_LOCK - account.pin_failures % FAILS_PER_LOCK)
    lock = LONG_LOCK if account.pin_failures >= LONG_LOCK_AFTER else SHORT_LOCK
    account.pin_locked_until = now + lock
    return Locked(int(lock.total_seconds()))


def check(
    session: Session, account: Account, pin: str, now: dt.datetime
) -> LoggedIn | WrongPin | Locked:
    """Log in to an account that already has a PIN."""
    assert account.pin_hash is not None
    if wait := seconds_locked(account, now):
        return Locked(wait)
    if verify_pin(pin, account.pin_hash):
        account.pin_failures, account.pin_locked_until = 0, None
        account.last_login_at = now
        result: LoggedIn | WrongPin | Locked = LoggedIn(account)
    else:
        result = _record_failure(account, now)
    session.add(account)
    session.commit()
    return result


def sign_up(
    session: Session, phone: str, pin: str, confirm: str, lang: str, now: dt.datetime,
    legacy: Worker | None = None,
) -> LoggedIn | BadNewPin | AdminOnly:  # fmt: skip
    """A new number (or one with no PIN yet) chooses its PIN and is logged in."""
    if accounts.is_admin_phone(phone):
        return AdminOnly()
    if not valid_pin(pin) or pin != confirm:
        return BadNewPin()
    account = accounts.by_phone(session, phone) or accounts.create(
        session, phone, lang, now, legacy
    )
    account.pin_hash = hash_pin(pin)
    account.pin_failures, account.pin_locked_until = 0, None
    account.last_login_at = now
    session.add(account)
    session.commit()
    return LoggedIn(account)


def set_pin(session: Session, phone: str, pin: str, now: dt.datetime) -> Account:
    """Server-side: give an admin number its PIN, or reset a forgotten one."""
    if not valid_pin(pin):
        raise ValueError("PIN must be 4 digits")
    account = accounts.by_phone(session, phone) or accounts.create(session, phone, "en", now)
    if accounts.is_admin_phone(phone):
        account.role = "admin"
    account.pin_hash = hash_pin(pin)
    account.pin_failures, account.pin_locked_until = 0, None
    session.add(account)
    session.commit()
    return account

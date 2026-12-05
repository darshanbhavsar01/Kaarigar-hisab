"""Sending and checking login codes, with the limits that keep SMS costs and guessing
in check. Every send is an `OtpChallenge` row, so the limits hold across restarts and
across Cloud Run instances."""

import datetime as dt
import hashlib
import hmac
import secrets
from dataclasses import dataclass

from sqlmodel import Session, col, func, select

from app.auth.providers import OtpProvider, OtpProviderError
from app.config import get_settings
from app.models import OtpChallenge

CODE_DIGITS = 6
CODE_TTL = dt.timedelta(minutes=5)
MAX_TRIES = 5
RESEND_AFTER = dt.timedelta(seconds=30)
WINDOW = dt.timedelta(hours=1)
PER_PHONE_PER_HOUR = 5
PER_IP_PER_HOUR = 20


@dataclass(frozen=True)
class Sent:
    challenge_id: int


@dataclass(frozen=True)
class Wait:
    """Too many codes asked for; try again after this many seconds."""

    seconds: int


@dataclass(frozen=True)
class Unavailable:
    """The provider failed, or today's cost cap is reached."""


@dataclass(frozen=True)
class Verified:
    phone: str


@dataclass(frozen=True)
class Wrong:
    tries_left: int


@dataclass(frozen=True)
class Expired:
    """Old, already used, or locked after too many wrong tries: ask for a new code."""


def _hash(challenge_id: int, code: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, f"otp:{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def _sent_since(session: Session, since: dt.datetime, **match: str) -> list[OtpChallenge]:
    query = select(OtpChallenge).where(
        OtpChallenge.created_at >= since, OtpChallenge.status != "failed"
    )
    for name, value in match.items():
        query = query.where(getattr(OtpChallenge, name) == value)
    return list(session.exec(query.order_by(col(OtpChallenge.created_at))))


def wait_seconds(session: Session, phone: str, ip: str, now: dt.datetime) -> int:
    """0 when a new code may be sent to this phone from this IP now."""
    by_phone = _sent_since(session, now - WINDOW, phone=phone)
    waits = []
    if by_phone and now - by_phone[-1].created_at < RESEND_AFTER:
        waits.append(RESEND_AFTER - (now - by_phone[-1].created_at))
    if len(by_phone) >= PER_PHONE_PER_HOUR:
        waits.append(by_phone[-PER_PHONE_PER_HOUR].created_at + WINDOW - now)
    by_ip = _sent_since(session, now - WINDOW, ip=ip) if ip else []
    if len(by_ip) >= PER_IP_PER_HOUR:
        waits.append(by_ip[-PER_IP_PER_HOUR].created_at + WINDOW - now)
    return max((int(w.total_seconds()) + 1 for w in waits), default=0)


def sent_today(session: Session, now: dt.datetime) -> int:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    query = select(func.count()).where(
        OtpChallenge.created_at >= midnight, OtpChallenge.status != "failed"
    )
    return session.exec(query).one()


def start(
    session: Session, provider: OtpProvider, phone: str, channel: str, lang: str, ip: str,
    now: dt.datetime,
) -> Sent | Wait | Unavailable:  # fmt: skip
    """Send a code to an already-normalised +91 number."""
    if wait := wait_seconds(session, phone, ip, now):
        return Wait(wait)
    if sent_today(session, now) >= get_settings().otp_daily_cap:
        return Unavailable()
    challenge = OtpChallenge(phone=phone, channel=channel, provider=provider.name, ip=ip,
                             created_at=now, expires_at=now + CODE_TTL)  # fmt: skip
    session.add(challenge)
    session.flush()
    assert challenge.id is not None
    code = None if provider.owns_codes else _new_code()
    if code is not None:
        challenge.code_hash = _hash(challenge.id, code)
    try:
        provider.send(phone, channel, lang, code)
    except OtpProviderError:
        challenge.status = "failed"
        session.commit()
        return Unavailable()
    session.commit()
    return Sent(challenge.id)


def _matches(provider: OtpProvider, challenge: OtpChallenge, code: str) -> bool:
    if challenge.code_hash is None:
        return provider.check(challenge.phone, code)
    assert challenge.id is not None
    return hmac.compare_digest(challenge.code_hash, _hash(challenge.id, code))


def verify(
    session: Session, provider: OtpProvider, challenge_id: int, code: str, now: dt.datetime
) -> Verified | Wrong | Expired | Unavailable:
    challenge = session.get(OtpChallenge, challenge_id)
    if challenge is None or challenge.status != "sent" or now > challenge.expires_at:
        return Expired()
    code = "".join(ch for ch in code if ch.isdigit())
    challenge.attempts += 1
    try:
        ok = len(code) == CODE_DIGITS and _matches(provider, challenge, code)
    except OtpProviderError:
        session.commit()
        return Unavailable()
    if ok:
        challenge.status, challenge.verified_at = "verified", now
    elif challenge.attempts >= MAX_TRIES:
        challenge.status = "locked"
    session.commit()
    if ok:
        return Verified(challenge.phone)
    return Expired() if challenge.status == "locked" else Wrong(MAX_TRIES - challenge.attempts)

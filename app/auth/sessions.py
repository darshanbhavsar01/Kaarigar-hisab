"""Logged-in browsers. The cookie carries a random token; the database keeps its hash,
so logout, "log out everywhere" and an admin's revoke take effect on the next request."""

import datetime as dt
import hashlib
import secrets

from sqlmodel import Session, col, select, update

from app.config import get_settings
from app.models import Account, AuthSession

# Moving the expiry on every request would write to the database on every page; once a
# day is enough for a 90-day session.
TOUCH_EVERY = dt.timedelta(days=1)
MAX_USER_AGENT = 200


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _lifetime(kind: str) -> dt.timedelta:
    settings = get_settings()
    if kind == "admin":
        return dt.timedelta(hours=settings.admin_session_hours)
    return dt.timedelta(days=settings.session_days)


def create(
    session: Session, account: Account, now: dt.datetime, user_agent: str = ""
) -> tuple[str, AuthSession]:
    """Returns the raw token (for the cookie, never stored) and the row."""
    assert account.id is not None
    kind = "admin" if account.role == "admin" else "user"
    token = secrets.token_urlsafe(32)
    row = AuthSession(token_hash=token_hash(token), account_id=account.id, kind=kind,
                      user_agent=user_agent[:MAX_USER_AGENT], created_at=now, last_seen_at=now,
                      expires_at=now + _lifetime(kind))  # fmt: skip
    session.add(row)
    session.commit()
    return token, row


def lookup(session: Session, token: str, now: dt.datetime) -> tuple[AuthSession, Account] | None:
    """The live session and its active account, or None."""
    if not token:
        return None
    row = session.exec(
        select(AuthSession).where(AuthSession.token_hash == token_hash(token))
    ).first()
    if row is None or row.revoked_at is not None or now >= row.expires_at:
        return None
    account = session.get(Account, row.account_id)
    if account is None or account.status != "active":
        return None
    # User sessions slide (she should not need a new code while she keeps using the app);
    # admin sessions end after a fixed number of hours.
    if row.kind == "user" and now - row.last_seen_at >= TOUCH_EVERY:
        row.last_seen_at, row.expires_at = now, now + _lifetime("user")
        session.add(row)
        session.commit()
    return row, account


def revoke(session: Session, token: str, now: dt.datetime) -> None:
    session.exec(
        update(AuthSession)
        .where(
            col(AuthSession.token_hash) == token_hash(token), col(AuthSession.revoked_at).is_(None)
        )
        .values(revoked_at=now)
    )
    session.commit()


def revoke_all(session: Session, account_id: int, now: dt.datetime) -> int:
    result = session.exec(
        update(AuthSession)
        .where(col(AuthSession.account_id) == account_id, col(AuthSession.revoked_at).is_(None))
        .values(revoked_at=now)
    )
    session.commit()
    return result.rowcount

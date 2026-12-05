"""What an admin may change on an account, each change written to AdminAuditLog."""

import datetime as dt

from sqlmodel import Session

from app.auth import sessions as auth_sessions
from app.models import Account, AdminAuditLog


def record(session: Session, admin: Account, action: str, target_id: int | None,
           now: dt.datetime, detail: str = "") -> None:  # fmt: skip
    assert admin.id is not None
    session.add(AdminAuditLog(admin_account_id=admin.id, action=action,
                              target_account_id=target_id, detail=detail,
                              created_at=now))  # fmt: skip
    session.commit()


def set_status(session: Session, admin: Account, target: Account, status: str,
               now: dt.datetime) -> bool:  # fmt: skip
    """Suspend or reactivate. An admin cannot suspend himself (no lock-out by mistake).
    Suspending also ends every session, so the account is logged out at once."""
    assert target.id is not None
    if status not in {"active", "suspended"} or target.id == admin.id:
        return False
    target.status = status
    session.add(target)
    session.commit()
    if status == "suspended":
        auth_sessions.revoke_all(session, target.id, now)
    record(session, admin, "suspend" if status == "suspended" else "reactivate", target.id, now)
    return True


def revoke_sessions(session: Session, admin: Account, target: Account, now: dt.datetime) -> int:
    assert target.id is not None
    ended = auth_sessions.revoke_all(session, target.id, now)
    record(session, admin, "revoke_sessions", target.id, now, detail=f"{ended} sessions")
    return ended

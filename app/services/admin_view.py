"""Admin portal numbers: who has an account and how much they use the app.

Metadata and counts only. No ledger amounts, names of her contacts or transcripts are
read here: the admin sees that a book is used, never what is in it."""

import datetime as dt
from collections import Counter
from dataclasses import dataclass

from sqlmodel import Session, col, func, or_, select

from app.auth.phones import display_phone
from app.models import (
    Account,
    AdminAuditLog,
    AuthSession,
    Contractor,
    OtpChallenge,
    ShareLink,
    VoiceLog,
    Worker,
)

PAGE = 50
ACTIVE_DAYS = 7


@dataclass(frozen=True)
class Overview:
    roles: dict[str, int]  # worker | contractor | admin | "" (profile not finished)
    modes: dict[str, int]  # karigar | karkhana books with an account
    new_7d: int
    active_7d: int
    suspended: int
    otp_today: dict[str, int]  # sent | verified | failed | locked


@dataclass(frozen=True)
class AccountRow:
    id: int
    phone: str
    name: str
    role: str
    mode: str | None
    language: str
    status: str
    created_at: dt.datetime
    last_login_at: dt.datetime | None
    contacts: int  # people in her book (worker) / karigars who sent him hisaab (contractor)
    entries: int  # confirmed voice / typed / photo entries
    links: int  # hisaab links she sent / he received


@dataclass(frozen=True)
class AccountDetail:
    row: AccountRow
    live_sessions: int
    audit: list[AdminAuditLog]


def _count_by(session: Session, column, *where) -> dict[str, int]:
    query = select(column, func.count()).group_by(column)
    for clause in where:
        query = query.where(clause)
    return {str(key or ""): n for key, n in session.exec(query).all()}


def _accounts_where(session: Session, *where) -> int:
    return session.exec(select(func.count()).select_from(Account).where(*where)).one()


def overview(session: Session, now: dt.datetime) -> Overview:
    week_ago = now - dt.timedelta(days=ACTIVE_DAYS)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return Overview(
        roles=_count_by(session, Account.role),
        modes=_count_by(session, Worker.mode, col(Worker.account_id).is_not(None)),
        new_7d=_accounts_where(session, Account.created_at >= week_ago),
        active_7d=_accounts_where(session, col(Account.last_login_at) >= week_ago),
        suspended=_accounts_where(session, Account.status == "suspended"),
        otp_today=_count_by(session, OtpChallenge.status, OtpChallenge.created_at >= midnight),
    )


def _worker_counts(session: Session, worker_ids: list[int]) -> tuple[Counter, Counter, Counter]:
    if not worker_ids:
        return Counter(), Counter(), Counter()
    contacts = session.exec(
        select(Contractor.worker_id, func.count())
        .where(col(Contractor.worker_id).in_(worker_ids))
        .group_by(Contractor.worker_id)
    ).all()
    entries = session.exec(
        select(VoiceLog.worker_id, func.count())
        .where(col(VoiceLog.worker_id).in_(worker_ids), VoiceLog.confirmed)
        .group_by(VoiceLog.worker_id)
    ).all()
    links = session.exec(
        select(ShareLink.worker_id, func.count())
        .where(col(ShareLink.worker_id).in_(worker_ids))
        .group_by(ShareLink.worker_id)
    ).all()
    return Counter(dict(contacts)), Counter(dict(entries)), Counter(dict(links))


def _received_counts(session: Session, phones: list[str]) -> tuple[Counter, Counter]:
    """Per contractor phone: how many karigars sent him links, and how many links."""
    if not phones:
        return Counter(), Counter()
    rows = session.exec(
        select(Contractor.phone, ShareLink.worker_id)
        .join(ShareLink, col(ShareLink.contractor_id) == Contractor.id)
        .where(col(Contractor.phone).in_(phones))
    ).all()
    senders = Counter({p: len({w for q, w in rows if q == p}) for p in phones})
    return senders, Counter(p for p, _ in rows)


def _rows(session: Session, found: list[Account]) -> list[AccountRow]:
    books = {
        w.account_id: w
        for w in session.exec(
            select(Worker).where(col(Worker.account_id).in_([a.id for a in found]))
        ).all()
    }
    worker_ids = [w.id for w in books.values() if w.id is not None]
    contacts, entries, links = _worker_counts(session, worker_ids)
    phones = [a.phone for a in found if a.role == "contractor"]
    senders, received = _received_counts(session, phones)
    rows = []
    for a in found:
        assert a.id is not None
        book = books.get(a.id)
        wid = book.id if book else None
        rows.append(AccountRow(
            id=a.id, phone=display_phone(a.phone), name=a.name, role=a.role,
            mode=book.mode if book else None, language=a.language, status=a.status,
            created_at=a.created_at, last_login_at=a.last_login_at,
            contacts=contacts[wid] if book else senders[a.phone],
            entries=entries[wid] if book else 0,
            links=links[wid] if book else received[a.phone],
        ))  # fmt: skip
    return rows


def search(session: Session, q: str = "") -> list[AccountRow]:
    """Newest accounts first; `q` matches part of the number or the name."""
    query = select(Account).order_by(col(Account.created_at).desc(), col(Account.id).desc())
    q = q.strip()
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        clauses = [col(Account.name).ilike(f"%{q}%")]
        if digits:
            clauses.append(col(Account.phone).contains(digits))
        query = query.where(or_(*clauses))
    return _rows(session, list(session.exec(query.limit(PAGE)).all()))


def account_detail(session: Session, account_id: int, now: dt.datetime) -> AccountDetail | None:
    account = session.get(Account, account_id)
    if account is None:
        return None
    live = session.exec(
        select(func.count())
        .select_from(AuthSession)
        .where(
            AuthSession.account_id == account_id,
            col(AuthSession.revoked_at).is_(None),
            AuthSession.expires_at > now,
        )
    ).one()
    audit = session.exec(
        select(AdminAuditLog)
        .where(AdminAuditLog.target_account_id == account_id)
        .order_by(col(AdminAuditLog.created_at).desc())
        .limit(20)
    ).all()
    return AccountDetail(_rows(session, [account])[0], live, list(audit))


def recent_audit(session: Session, limit: int = 100) -> list[tuple[AdminAuditLog, str, str]]:
    """Latest admin actions with the admin's and the target's numbers."""
    rows = session.exec(
        select(AdminAuditLog).order_by(col(AdminAuditLog.created_at).desc()).limit(limit)
    ).all()
    ids = {r.admin_account_id for r in rows} | {r.target_account_id for r in rows}
    phones = {
        a.id: display_phone(a.phone)
        for a in session.exec(select(Account).where(col(Account.id).in_(ids))).all()
    }
    return [
        (r, phones.get(r.admin_account_id, "?"), phones.get(r.target_account_id, "")) for r in rows
    ]

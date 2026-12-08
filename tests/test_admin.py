"""Admin portal: only ADMIN_PHONES get in (their PIN is set on the server), it shows
counts not contents, every change needs the CSRF token and lands in the audit log."""

import re

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.auth import accounts, pin_login
from app.config import Settings
from app.models import Account, AdminAuditLog, AuthSession, Contractor, Worker, utcnow
from app.web import SESSION_COOKIE
from tests.auth_helpers import PIN, login, new_worker

ADMIN = "9000000001"


@pytest.fixture(autouse=True)
def admin_numbers(monkeypatch: pytest.MonkeyPatch) -> Settings:
    settings = Settings(admin_phones=f"+91{ADMIN}")
    monkeypatch.setattr(accounts, "get_settings", lambda: settings)
    return settings


@pytest.fixture(autouse=True)
def admin_pin(session: Session, admin_numbers: Settings) -> None:
    """What `python -m app.auth.set_pin` does on the server for an admin number."""
    pin_login.set_pin(session, f"+91{ADMIN}", PIN, utcnow())


def worker_account(client: TestClient, session: Session, name: str = "Asha") -> Account:
    new_worker(client, name)
    return session.exec(select(Account).where(Account.name == name)).one()


def as_admin(client: TestClient) -> TestClient:
    client.cookies.clear()
    login(client, ADMIN, lang="en")
    return client


def csrf(page: str) -> str:
    match = re.search(r'name="csrf" value="([0-9a-f]+)"', page)
    assert match
    return match.group(1)


def test_admin_number_lands_on_the_dashboard(client: TestClient) -> None:
    login(client, ADMIN)
    page = client.get("/admin")
    assert page.status_code == 200 and "Overview" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert client.get("/", follow_redirects=False).headers["location"] == "/admin"


def test_everyone_else_gets_404_or_login(client: TestClient) -> None:
    assert client.get("/admin", follow_redirects=False).headers["location"] == "/onboarding"
    new_worker(client, "Asha")
    assert client.get("/admin").status_code == 404
    assert client.get("/admin/audit").status_code == 404


def test_removing_the_number_from_settings_removes_access(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    as_admin(client)
    monkeypatch.setattr(accounts, "get_settings", lambda: Settings(admin_phones=""))
    assert client.get("/admin").status_code == 404


def test_dashboard_counts_and_search(client: TestClient, session: Session) -> None:
    worker_account(client, session, "Asha")
    worker_account(client, session, "Meena")
    as_admin(client)
    page = client.get("/admin").text
    assert "Asha" in page and "Meena" in page and "Karigar books" in page
    found = client.get("/admin?q=mee").text
    assert "Meena" in found and "Asha" not in found
    assert "No accounts match." in client.get("/admin?q=zzz").text
    by_digits = client.get(f"/admin?q={ADMIN[-4:]}").text
    assert "+91 90000 00001" in by_digits


def test_counts_not_contents(client: TestClient, session: Session) -> None:
    account = worker_account(client, session)
    book = session.exec(select(Worker).where(Worker.account_id == account.id)).one()
    session.add(Contractor(worker_id=book.id or 0, name="Kamlesh Seth", phone="+919825012345"))
    session.commit()
    as_admin(client)
    page = client.get(f"/admin/accounts/{account.id}").text
    assert "Asha" in page and "Logged-in devices" in page
    assert re.search(r"Contacts</dt><dd[^>]*>1<", page)
    for private in ("Kamlesh", "98250", "₹"):
        assert private not in page


def test_suspend_needs_csrf_logs_out_and_is_audited(client: TestClient, session: Session) -> None:
    from fastapi.testclient import TestClient as Client

    from app.main import app

    target = worker_account(client, session)
    her_token = client.cookies[SESSION_COOKIE]
    as_admin(client)
    page = client.get(f"/admin/accounts/{target.id}").text
    url = f"/admin/accounts/{target.id}/status"
    assert client.post(url, data={"status": "suspended"}).status_code == 403
    assert client.post(url, data={"status": "suspended", "csrf": "0" * 64}).status_code == 403
    client.post(url, data={"status": "suspended", "csrf": csrf(page)})
    session.refresh(target)
    assert target.status == "suspended"
    live = session.exec(
        select(AuthSession).where(
            AuthSession.account_id == target.id, col(AuthSession.revoked_at).is_(None)
        )
    ).all()
    assert live == []
    with Client(app) as her:  # her phone: the old session no longer opens the book
        her.cookies.set(SESSION_COOKIE, her_token)
        assert her.get("/", follow_redirects=False).headers["location"] == "/onboarding"
    client.post(url, data={"status": "active", "csrf": csrf(page)})
    session.refresh(target)
    assert target.status == "active"
    actions = [a.action for a in session.exec(select(AdminAuditLog)).all()]
    assert actions[:1] == ["view_account"] and "suspend" in actions and "reactivate" in actions
    audit = client.get("/admin/audit").text
    assert "Suspended" in audit and "Reactivated" in audit


def test_revoke_sessions_and_no_self_suspend(client: TestClient, session: Session) -> None:
    target = worker_account(client, session)
    as_admin(client)
    me = session.exec(select(Account).where(Account.role == "admin")).one()
    page = client.get(f"/admin/accounts/{target.id}").text
    client.post(f"/admin/accounts/{target.id}/revoke-sessions", data={"csrf": csrf(page)})
    log = session.exec(select(AdminAuditLog).where(AdminAuditLog.action == "revoke_sessions")).one()
    assert log.detail == "1 sessions"
    own = client.get(f"/admin/accounts/{me.id}").text
    assert "Suspend account" not in own
    client.post(f"/admin/accounts/{me.id}/status", data={"status": "suspended", "csrf": csrf(page)})
    session.refresh(me)
    assert me.status == "active"


def test_unknown_account_is_404(client: TestClient) -> None:
    as_admin(client)
    assert client.get("/admin/accounts/9999").status_code == 404

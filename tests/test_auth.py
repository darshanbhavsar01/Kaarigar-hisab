"""Phone + PIN login: numbers, sign-up, PIN checks and lockout, sessions, the profile
step, roles."""

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth import accounts, pin_login
from app.auth import sessions as auth_sessions
from app.auth.phones import display_phone, mask_phone, normalise_phone
from app.config import Settings
from app.models import Account, AuthSession, Worker
from app.web import COOKIE, SESSION_COOKIE, _serializer
from tests.auth_helpers import PIN, login, new_worker

NOW = dt.datetime(2026, 12, 6, 10, 0, tzinfo=dt.UTC)


# --- Phone numbers ---


@pytest.mark.parametrize(
    "raw",
    ["9825012345", "98250 12345", "+91 98250-12345", "919825012345", "09825012345"],
)
def test_indian_mobile_numbers_normalise(raw: str) -> None:
    assert normalise_phone(raw) == "+919825012345"


@pytest.mark.parametrize("raw", ["", "12345", "5825012345", "+1 415 555 0100", "98250123456"])
def test_other_numbers_are_refused(raw: str) -> None:
    assert normalise_phone(raw) is None


def test_phone_display() -> None:
    assert mask_phone("+919825012345") == "+91 98•••••345"
    assert display_phone("+919825012345") == "+91 98250 12345"


# --- PIN sign-up and checks (service level, with a fixed clock) ---

PHONE = "+919825012345"


def signed_up(session: Session) -> Account:
    result = pin_login.sign_up(session, PHONE, PIN, PIN, "hi", NOW)
    assert isinstance(result, pin_login.LoggedIn)
    return result.account


def test_pin_is_stored_hashed_and_logs_in(session: Session) -> None:
    account = signed_up(session)
    assert account.pin_hash and PIN not in account.pin_hash
    assert account.consent_at == NOW and account.last_login_at == NOW
    assert pin_login.check(session, account, PIN, NOW) == pin_login.LoggedIn(account)


@pytest.mark.parametrize(("pin", "confirm"), [("2580", "2581"), ("258", "258"), ("abcd", "abcd")])
def test_sign_up_needs_four_matching_digits(session: Session, pin: str, confirm: str) -> None:
    assert pin_login.sign_up(session, PHONE, pin, confirm, "hi", NOW) == pin_login.BadNewPin()
    assert session.exec(select(Account)).all() == []


def test_five_wrong_pins_lock_for_15_minutes(session: Session) -> None:
    account = signed_up(session)
    for left in (4, 3, 2, 1):
        assert pin_login.check(session, account, "0000", NOW) == pin_login.WrongPin(left)
    assert pin_login.check(session, account, "0000", NOW) == pin_login.Locked(15 * 60)
    # While locked, even the right PIN is not checked.
    soon = NOW + dt.timedelta(minutes=5)
    assert pin_login.check(session, account, PIN, soon) == pin_login.Locked(10 * 60 + 1)
    later = NOW + pin_login.SHORT_LOCK
    assert isinstance(pin_login.check(session, account, PIN, later), pin_login.LoggedIn)
    assert (account.pin_failures, account.pin_locked_until) == (0, None)


def test_ten_wrong_pins_in_a_row_lock_for_a_day(session: Session) -> None:
    account = signed_up(session)
    at = NOW
    for _ in range(2 * pin_login.FAILS_PER_LOCK):
        result = pin_login.check(session, account, "0000", at)
        at += pin_login.SHORT_LOCK
    assert result == pin_login.Locked(24 * 3600)
    session.expire_all()  # the lock is in the database, not in memory
    stored = session.exec(select(Account)).one()
    assert pin_login.seconds_locked(stored, at) > 23 * 3600


def test_admin_numbers_cannot_sign_up_from_the_web(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(accounts, "get_settings", lambda: Settings(admin_phones="98250 12345"))
    assert pin_login.sign_up(session, PHONE, PIN, PIN, "en", NOW) == pin_login.AdminOnly()
    account = pin_login.set_pin(session, PHONE, "1357", NOW)  # the server command
    assert account.role == "admin" and accounts.is_admin(account)
    assert accounts.home_path(account) == "/admin"
    assert isinstance(pin_login.check(session, account, "1357", NOW), pin_login.LoggedIn)
    monkeypatch.setattr(accounts, "get_settings", lambda: Settings(admin_phones=""))
    assert not accounts.is_admin(account)  # removing the number takes the rights away


def test_set_pin_resets_a_forgotten_pin_and_the_lock(session: Session) -> None:
    account = signed_up(session)
    for _ in range(pin_login.FAILS_PER_LOCK):
        pin_login.check(session, account, "0000", NOW)
    pin_login.set_pin(session, PHONE, "1357", NOW)
    assert isinstance(pin_login.check(session, account, "1357", NOW), pin_login.LoggedIn)
    with pytest.raises(ValueError):
        pin_login.set_pin(session, PHONE, "12", NOW)


# --- The flow in the browser ---


def test_first_sign_up_profile_then_home(client: TestClient, session: Session) -> None:
    page = client.get("/login?lang=en").text
    assert "Log in with your mobile number" in page and "WhatsApp" not in page
    client.post("/login", data={"phone": "98250 12345", "lang": "en"})
    signup = client.get("/login/pin").text
    assert "Choose a 4-digit PIN" in signup and "+91 98250 12345" in signup
    response = client.post("/login/pin", data={"pin": PIN, "confirm": PIN}, follow_redirects=False)
    assert response.headers["location"] == "/onboarding/name?lang=en"
    assert SESSION_COOKIE in client.cookies
    # Logged in but no profile yet: her book is not open, the profile step is.
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding/name?lang=en"
    home = client.post("/onboarding", data={"lang": "en", "name": "Asha", "mode": "karigar"})
    assert "Asha" in home.text
    account = session.exec(select(Account)).one()
    assert (account.phone, account.role, account.name) == ("+919825012345", "worker", "Asha")
    assert account.consent_at is not None
    worker = session.exec(select(Worker).where(Worker.account_id == account.id)).one()
    assert worker.name == "Asha"
    assert "+91 98250 12345" in client.get("/settings").text


def test_returning_login_asks_for_the_pin_and_skips_profile(client: TestClient) -> None:
    phone = login(client)
    client.post("/onboarding", data={"lang": "hinglish", "name": "Meena"})
    client.post("/logout")
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding"
    client.post("/login", data={"phone": phone, "lang": "hinglish"})
    page = client.get("/login/pin").text
    assert "Apna PIN daaliye" in page and "PIN chuniye" not in page
    response = client.post("/login/pin", data={"pin": PIN}, follow_redirects=False)
    assert response.headers["location"] == "/"
    assert "Meena" in client.get("/").text


def test_wrong_pin_and_lock_messages(client: TestClient) -> None:
    phone = login(client)
    client.post("/logout")
    client.post("/login", data={"phone": phone, "lang": "hinglish"})
    assert "Galat PIN. 4 baar aur." in client.post("/login/pin", data={"pin": "0000"}).text
    for _ in range(3):
        client.post("/login/pin", data={"pin": "0000"})
    locked = client.post("/login/pin", data={"pin": "0000"}).text
    assert "15 minute baad" in locked
    assert SESSION_COOKIE not in client.cookies


def test_sign_up_pins_must_match(client: TestClient, session: Session) -> None:
    client.post("/login", data={"phone": "9825012345", "lang": "hinglish"})
    page = client.post("/login/pin", data={"pin": "2580", "confirm": "2581"}).text
    assert "PIN mel nahi khaye" in page
    assert session.exec(select(Account)).all() == []


def test_admin_number_is_turned_away_from_sign_up(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(accounts, "get_settings", lambda: Settings(admin_phones="9825012345"))
    client.post("/login", data={"phone": "9825012345", "lang": "en"})
    assert "set up by the team" in client.get("/login/pin").text
    page = client.post("/login/pin", data={"pin": PIN, "confirm": PIN}).text
    assert "set up by the team" in page and SESSION_COOKIE not in client.cookies


def test_bad_number_is_refused_on_the_page(client: TestClient) -> None:
    page = client.post("/login", data={"phone": "12345", "lang": "hinglish"}).text
    assert "10 ank ka mobile number daaliye." in page
    assert client.get("/login/pin", follow_redirects=False).headers["location"] == "/login"


def test_logout_revokes_the_session_on_the_server(client: TestClient, session: Session) -> None:
    new_worker(client, "Asha")
    token = client.cookies[SESSION_COOKIE]
    client.post("/settings/logout")
    row = session.exec(select(AuthSession)).one()
    assert row.revoked_at is not None
    client.cookies.set(SESSION_COOKIE, token)  # a copied cookie is useless after logout
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding"


def test_session_slides_and_expires(session: Session) -> None:
    account = Account(phone="+919825012345", role="worker")
    session.add(account)
    session.commit()
    token, row = auth_sessions.create(session, account, NOW)
    assert row.expires_at == NOW + dt.timedelta(days=90)
    later = NOW + dt.timedelta(days=80)
    assert auth_sessions.lookup(session, token, later) is not None
    session.refresh(row)
    assert row.expires_at == later + dt.timedelta(days=90)
    assert auth_sessions.lookup(session, token, later + dt.timedelta(days=91)) is None
    assert auth_sessions.lookup(session, "not-a-token", NOW) is None


def test_suspended_account_is_logged_out_and_cannot_log_in(
    client: TestClient, session: Session
) -> None:
    phone = login(client)
    client.post("/onboarding", data={"lang": "hinglish", "name": "Asha"})
    account = session.exec(select(Account)).one()
    account.status = "suspended"
    session.add(account)
    session.commit()
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding"
    client.post("/login", data={"phone": phone, "lang": "hinglish"})
    page = client.post("/login/pin", data={"pin": PIN}).text
    assert "Yeh account abhi band hai" in page


def test_book_made_before_phone_login_is_adopted(client: TestClient, session: Session) -> None:
    old = Worker(name="Kamla", language="gu")
    session.add(old)
    session.commit()
    client.cookies.set(COOKIE, _serializer().dumps(old.id))
    # Without a login the old cookie alone no longer opens a real book.
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding"
    login(client)
    session.refresh(old)
    account = session.exec(select(Account)).one()
    assert old.account_id == account.id and account.role == "worker"
    assert "Kamla" in client.get("/").text


def test_demo_book_is_never_adopted(client: TestClient, session: Session) -> None:
    client.post("/onboarding/demo")
    login(client)
    demo = session.exec(select(Worker).where(Worker.is_demo, Worker.mode == "karigar")).one()
    assert demo.account_id is None
    assert (
        client.get("/", follow_redirects=False).headers["location"].startswith("/onboarding/name")
    )


def test_demo_replaces_a_login_in_this_browser(client: TestClient, session: Session) -> None:
    new_worker(client, "Asha")
    client.post("/onboarding/demo")
    assert SESSION_COOKIE not in client.cookies
    assert "Sunita ben" in client.get("/").text
    assert session.exec(select(AuthSession)).one().revoked_at is not None


def test_logged_in_visitor_skips_language_and_login_pages(client: TestClient) -> None:
    new_worker(client, "Asha")
    assert client.get("/onboarding", follow_redirects=False).headers["location"] == "/"
    assert client.get("/login", follow_redirects=False).headers["location"] == "/"
    profile = client.get("/onboarding/name", follow_redirects=False)
    assert profile.headers["location"] == "/"


def test_login_cookie_cannot_be_forged(client: TestClient) -> None:
    client.cookies.set("kh_login", json.dumps({"phone": "+919825012345", "lang": "en"}))
    assert client.get("/login/pin", follow_redirects=False).headers["location"] == "/login"

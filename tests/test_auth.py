"""Phone login: numbers, codes and their limits, sessions, the profile step, roles."""

import datetime as dt
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.auth import accounts, otp
from app.auth import sessions as auth_sessions
from app.auth.phones import display_phone, mask_phone, normalise_phone
from app.auth.providers import (
    ConsoleOtp,
    OtpProviderError,
    TwilioVerifyOtp,
    build_provider,
)
from app.config import Settings
from app.models import Account, AuthSession, OtpChallenge, Worker
from app.web import COOKIE, SESSION_COOKIE, _serializer
from tests.auth_helpers import login, new_worker, request_code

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


# --- Codes and limits (service level, with a fixed clock) ---


class Failing(ConsoleOtp):
    def send(self, phone: str, channel: str, lang: str, code: str | None) -> None:
        raise OtpProviderError("down")


def test_code_is_stored_hashed_and_verifies_once(session: Session) -> None:
    console = ConsoleOtp()
    sent = otp.start(session, console, "+919825012345", "sms", "hi", "1.1.1.1", NOW)
    assert isinstance(sent, otp.Sent)
    code = console.last_code["+919825012345"]
    row = session.get(OtpChallenge, sent.challenge_id)
    assert row is not None and row.code_hash and code not in row.code_hash
    assert otp.verify(session, console, sent.challenge_id, code, NOW) == otp.Verified(
        "+919825012345"
    )
    # A used code cannot log in again.
    assert otp.verify(session, console, sent.challenge_id, code, NOW) == otp.Expired()


def test_wrong_codes_lock_after_five(session: Session) -> None:
    console = ConsoleOtp()
    sent = otp.start(session, console, "+919825012345", "sms", "hi", "", NOW)
    assert isinstance(sent, otp.Sent)
    right = console.last_code["+919825012345"]
    wrong = "000000" if right != "000000" else "111111"
    for left in (4, 3, 2, 1):
        assert otp.verify(session, console, sent.challenge_id, wrong, NOW) == otp.Wrong(left)
    assert otp.verify(session, console, sent.challenge_id, wrong, NOW) == otp.Expired()
    assert otp.verify(session, console, sent.challenge_id, right, NOW) == otp.Expired()


def test_code_expires_after_five_minutes(session: Session) -> None:
    console = ConsoleOtp()
    sent = otp.start(session, console, "+919825012345", "sms", "hi", "", NOW)
    assert isinstance(sent, otp.Sent)
    code = console.last_code["+919825012345"]
    later = NOW + otp.CODE_TTL + dt.timedelta(seconds=1)
    assert otp.verify(session, console, sent.challenge_id, code, later) == otp.Expired()


def test_resend_waits_30_seconds_then_hourly_cap(session: Session) -> None:
    console, phone = ConsoleOtp(), "+919825012345"
    assert isinstance(otp.start(session, console, phone, "sms", "hi", "", NOW), otp.Sent)
    assert otp.start(session, console, phone, "sms", "hi", "", NOW + dt.timedelta(seconds=10)) == (
        otp.Wait(21)
    )
    at = NOW
    for _ in range(otp.PER_PHONE_PER_HOUR - 1):
        at += dt.timedelta(minutes=1)
        assert isinstance(otp.start(session, console, phone, "sms", "hi", "", at), otp.Sent)
    blocked = otp.start(session, console, phone, "sms", "hi", "", at + dt.timedelta(minutes=1))
    assert isinstance(blocked, otp.Wait) and blocked.seconds > 30 * 60
    # Another number is not held up by this one.
    other = otp.start(session, console, "+919825099999", "sms", "hi", "", at)
    assert isinstance(other, otp.Sent)


def test_one_ip_cannot_spray_many_numbers(session: Session) -> None:
    console = ConsoleOtp()
    for i in range(otp.PER_IP_PER_HOUR):
        sent = otp.start(session, console, f"+9198250{i:05d}", "sms", "hi", "6.6.6.6", NOW)
        assert isinstance(sent, otp.Sent)
    blocked = otp.start(session, console, "+919999999999", "sms", "hi", "6.6.6.6", NOW)
    assert isinstance(blocked, otp.Wait)


def test_daily_cap_and_provider_failure(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    capped = Settings(otp_daily_cap=1)
    monkeypatch.setattr(otp, "get_settings", lambda: capped)
    failed = otp.start(session, Failing(), "+919825012345", "sms", "hi", "", NOW)
    assert failed == otp.Unavailable()
    rows = session.exec(select(OtpChallenge)).all()
    assert [r.status for r in rows] == ["failed"]
    # A failed send does not count against her, so she can try again at once.
    assert isinstance(otp.start(session, ConsoleOtp(), "+919825012345", "sms", "hi", "", NOW),
                      otp.Sent)  # fmt: skip
    assert otp.start(session, ConsoleOtp(), "+919825099999", "sms", "hi", "", NOW) == (
        otp.Unavailable()
    )


# --- Twilio Verify (no network: a mock transport answers) ---


def twilio(handler) -> TwilioVerifyOtp:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return TwilioVerifyOtp("AC1", "token", "VA1", client=client)


def test_twilio_send_and_check() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/Verifications"):
            return httpx.Response(201, json={"status": "pending"})
        approved = b"Code=123456" in request.content
        return httpx.Response(200, json={"status": "approved" if approved else "pending"})

    provider = twilio(handler)
    provider.send("+919825012345", "whatsapp", "hinglish", None)
    body = seen[0].content.decode()
    assert seen[0].url.path == "/v2/Services/VA1/Verifications"
    assert "To=%2B919825012345" in body and "Channel=whatsapp" in body and "Locale=hi" in body
    assert seen[0].headers["authorization"].startswith("Basic ")
    assert provider.check("+919825012345", "123456") is True
    assert provider.check("+919825012345", "654321") is False


def test_twilio_errors() -> None:
    gone = twilio(lambda r: httpx.Response(404, json={"code": 20404}))
    assert gone.check("+919825012345", "123456") is False
    broken = twilio(lambda r: httpx.Response(500))
    with pytest.raises(OtpProviderError):
        broken.send("+919825012345", "sms", "gu", None)
    with pytest.raises(OtpProviderError):
        broken.check("+919825012345", "123456")


def test_provider_choice() -> None:
    assert isinstance(build_provider(Settings(otp_provider="console")), ConsoleOtp)
    with pytest.raises(OtpProviderError):
        build_provider(Settings(otp_provider="twilio"))
    full = Settings(otp_provider="twilio", twilio_account_sid="AC1", twilio_auth_token="t",
                    twilio_verify_service_sid="VA1")  # fmt: skip
    assert isinstance(build_provider(full), TwilioVerifyOtp)


def test_twilio_owned_code_is_checked_by_twilio(session: Session) -> None:
    provider = twilio(
        lambda r: httpx.Response(
            201 if r.url.path.endswith("/Verifications") else 200,
            json={"status": "approved" if b"Code=246810" in r.content else "pending"},
        )
    )
    sent = otp.start(session, provider, "+919825012345", "whatsapp", "en", "", NOW)
    assert isinstance(sent, otp.Sent)
    row = session.get(OtpChallenge, sent.challenge_id)
    assert row is not None and row.code_hash is None and row.provider == "twilio"
    assert otp.verify(session, provider, sent.challenge_id, "111111", NOW) == otp.Wrong(4)
    assert isinstance(otp.verify(session, provider, sent.challenge_id, "246810", NOW), otp.Verified)


# --- The flow in the browser ---


def age_codes(session: Session) -> None:
    """As if the earlier codes were sent a while ago (past the 30-second resend wait)."""
    for row in session.exec(select(OtpChallenge)).all():
        row.created_at -= dt.timedelta(minutes=2)
        session.add(row)
    session.commit()


def test_first_login_profile_then_home(client: TestClient, session: Session) -> None:
    page = client.get("/login?lang=en").text
    assert "Log in with your mobile number" in page and "WhatsApp" in page
    code = request_code(client, "98250 12345", "en")
    code_page = client.get("/login/code").text
    assert "+91 98•••••345" in code_page and code in code_page  # local-only test hint
    response = client.post("/login/code", data={"code": code}, follow_redirects=False)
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


def test_returning_login_skips_profile(client: TestClient, session: Session) -> None:
    phone = login(client)
    client.post("/onboarding", data={"lang": "hinglish", "name": "Meena"})
    client.post("/logout")
    age_codes(session)
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding"
    code = request_code(client, phone)
    response = client.post("/login/code", data={"code": code}, follow_redirects=False)
    assert response.headers["location"] == "/"
    assert "Meena" in client.get("/").text


def test_wrong_code_and_resend_messages(client: TestClient) -> None:
    code = request_code(client, "9825012345")
    wrong = "000000" if code != "000000" else "111111"
    assert "Galat code. 4 baar aur." in client.post("/login/code", data={"code": wrong}).text
    resend = client.post("/login/resend", data={"channel": "whatsapp"}).text
    assert "second ruk kar naya code maangiye" in resend


def test_bad_number_is_refused_on_the_page(client: TestClient) -> None:
    page = client.post("/login", data={"phone": "12345", "lang": "hinglish"}).text
    assert "10 ank ka mobile number daaliye." in page
    assert client.get("/login/code", follow_redirects=False).headers["location"] == "/login"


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
    age_codes(session)
    code = request_code(client, phone)
    page = client.post("/login/code", data={"code": code}).text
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


def test_admin_number_gets_admin_role(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    admins = Settings(admin_phones="98250 12345, +91 99999 00000")
    monkeypatch.setattr(accounts, "get_settings", lambda: admins)
    account = accounts.login(session, "+919825012345", "en", NOW)
    assert account.role == "admin" and accounts.is_admin(account)
    assert accounts.home_path(account) == "/admin"
    monkeypatch.setattr(accounts, "get_settings", lambda: Settings(admin_phones=""))
    assert not accounts.is_admin(account)  # removing the number takes the rights away


def test_logged_in_visitor_skips_language_and_login_pages(client: TestClient) -> None:
    new_worker(client, "Asha")
    assert client.get("/onboarding", follow_redirects=False).headers["location"] == "/"
    assert client.get("/login", follow_redirects=False).headers["location"] == "/"
    profile = client.get("/onboarding/name", follow_redirects=False)
    assert profile.headers["location"] == "/"


def test_dev_code_hint_is_local_only(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import auth as auth_router

    code = request_code(client, "9825012345")
    assert code in client.get("/login/code").text
    prod = Settings(app_env="prod")
    monkeypatch.setattr(auth_router, "get_settings", lambda: prod)
    assert code not in client.get("/login/code").text


def test_otp_cookie_cannot_be_forged(client: TestClient) -> None:
    client.cookies.set("kh_otp", json.dumps({"cid": 1, "phone": "+919825012345"}))
    assert client.get("/login/code", follow_redirects=False).headers["location"] == "/login"

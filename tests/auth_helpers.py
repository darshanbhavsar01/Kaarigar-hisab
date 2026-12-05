"""Log in through the real phone + code flow (console provider) in tests."""

import itertools

from fastapi.testclient import TestClient

from app.auth.phones import normalise_phone
from app.auth.providers import ConsoleOtp, get_otp_provider
from app.main import app

# A fresh number per login, so the 30-second resend limit never links two tests' logins.
_numbers = itertools.count(1)


def next_phone() -> str:
    return f"98{next(_numbers):08d}"


def provider() -> ConsoleOtp:
    found = app.dependency_overrides[get_otp_provider]()
    assert isinstance(found, ConsoleOtp)
    return found


def request_code(client: TestClient, phone: str, lang: str = "hinglish") -> str:
    client.post("/login", data={"phone": phone, "lang": lang, "channel": "sms"})
    number = normalise_phone(phone)
    assert number is not None
    return provider().last_code[number]


def login(client: TestClient, phone: str | None = None, lang: str = "hinglish") -> str:
    """Logs in (creating the account on first use); returns the number used."""
    phone = phone or next_phone()
    code = request_code(client, phone, lang)
    client.post("/login/code", data={"code": code})
    return phone


def new_worker(client: TestClient, name: str, lang: str = "hinglish", mode: str = "karigar") -> str:
    """A new number, its profile step, and the home page it lands on (HTML)."""
    login(client, lang=lang)
    return client.post("/onboarding", data={"lang": lang, "name": name, "mode": mode}).text

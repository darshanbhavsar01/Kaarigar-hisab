"""Sign up / log in through the real phone + PIN flow in tests."""

import itertools

from fastapi.testclient import TestClient

from app.main import app  # noqa: F401  (the app must be importable before clients exist)

PIN = "2580"
# A fresh number per sign-up, so tests never share an account by accident.
_numbers = itertools.count(1)


def next_phone() -> str:
    return f"98{next(_numbers):08d}"


def login(client: TestClient, phone: str | None = None, lang: str = "hinglish",
          pin: str = PIN) -> str:  # fmt: skip
    """Signs up on first use (choosing `pin`), else logs in; returns the number used."""
    phone = phone or next_phone()
    client.post("/login", data={"phone": phone, "lang": lang})
    client.post("/login/pin", data={"pin": pin, "confirm": pin})
    return phone


def new_worker(client: TestClient, name: str, lang: str = "hinglish", mode: str = "karigar") -> str:
    """A new number, its profile step, and the home page it lands on (HTML)."""
    login(client, lang=lang)
    return client.post("/onboarding", data={"lang": lang, "name": name, "mode": mode}).text

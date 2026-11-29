"""PIN lock: hashing, guessing brake, unlock flow and the 30-minute idle lock."""

import pytest
from fastapi.testclient import TestClient

from app.services import pin as pins
from app.web import UNLOCK_COOKIE


def test_hash_and_verify() -> None:
    stored = pins.hash_pin("4321")
    assert stored.startswith("pbkdf2_sha256$200000$")
    assert pins.verify_pin("4321", stored)
    assert not pins.verify_pin("1234", stored)
    assert pins.hash_pin("4321") != stored  # salted
    assert not pins.verify_pin("4321", "garbage")


@pytest.mark.parametrize(
    ("value", "ok"), [("0000", True), ("123", False), ("12a4", False), ("12345", False)]
)
def test_valid_pin(value: str, ok: bool) -> None:
    assert pins.valid_pin(value) is ok


def test_guard_locks_out_after_five_wrong_tries() -> None:
    now = [0.0]
    guard = pins.PinGuard(clock=lambda: now[0])
    stored = pins.hash_pin("1111")
    for left in (4, 3, 2, 1):
        assert guard.check(7, "0000", stored) is False
        assert guard.tries_left(7) == left
    assert guard.check(7, "0000", stored) is False  # 5th wrong: locked
    assert guard.seconds_locked(7) == pins.LOCKOUT_S
    assert guard.check(7, "1111", stored) is None  # even the right PIN waits
    now[0] = pins.LOCKOUT_S + 1
    assert guard.check(7, "1111", stored) is True
    assert guard.tries_left(7) == pins.MAX_ATTEMPTS


@pytest.fixture(autouse=True)
def fresh_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pins, "guard", pins.PinGuard())


def set_pin(client: TestClient, value: str = "2468", confirm: str | None = None):
    data = {"pin": value, "confirm": value if confirm is None else confirm}
    return client.post("/settings/pin", data=data, follow_redirects=False)


def test_set_pin_keeps_her_in_then_locks_when_idle(demo_client: TestClient) -> None:
    response = set_pin(demo_client)
    assert response.headers["location"] == "/settings?pin=saved"
    assert "PIN lag gaya." in demo_client.get("/settings?pin=saved").text
    assert demo_client.get("/", follow_redirects=False).status_code == 200
    demo_client.cookies.delete(UNLOCK_COOKIE)  # what 30 idle minutes do
    assert demo_client.get("/", follow_redirects=False).headers["location"] == "/unlock"
    htmx = demo_client.get("/contractors", headers={"HX-Request": "true"})
    assert htmx.headers["HX-Redirect"] == "/unlock"


def test_unlock_wrong_then_right(demo_client: TestClient) -> None:
    set_pin(demo_client)
    demo_client.cookies.delete(UNLOCK_COOKIE)
    page = demo_client.get("/unlock").text
    assert "Apna PIN daaliye" in page and "Sunita ben" in page
    wrong = demo_client.post("/unlock", data={"pin": "0000"})
    assert "Galat PIN. 4 baar aur." in wrong.text
    right = demo_client.post("/unlock", data={"pin": "2468"}, follow_redirects=False)
    assert right.headers["location"] == "/"
    assert demo_client.get("/", follow_redirects=False).status_code == 200


def test_lockout_message_after_five_wrong(demo_client: TestClient) -> None:
    set_pin(demo_client)
    demo_client.cookies.delete(UNLOCK_COOKIE)
    for _ in range(4):
        demo_client.post("/unlock", data={"pin": "0000"})
    fifth = demo_client.post("/unlock", data={"pin": "0000"}).text
    assert "Bahut baar galat. 5 minute baad" in fifth
    sixth = demo_client.post("/unlock", data={"pin": "2468"}).text
    assert "Bahut baar galat." in sixth


def test_mismatch_and_invalid_pin_are_refused(demo_client: TestClient) -> None:
    assert set_pin(demo_client, "1234", "4321").headers["location"] == "/settings?pin=mismatch"
    assert set_pin(demo_client, "12").headers["location"] == "/settings?pin=mismatch"
    assert "PIN mel nahi khaye" in demo_client.get("/settings?pin=mismatch").text
    assert demo_client.get("/", follow_redirects=False).status_code == 200  # still no PIN


def test_lock_now_and_remove(demo_client: TestClient) -> None:
    set_pin(demo_client)
    settings = demo_client.get("/settings").text
    assert "PIN laga hua hai." in settings and "Abhi taala lagao" in settings
    locked = demo_client.post("/settings/lock", follow_redirects=False)
    assert locked.headers["location"] == "/unlock"
    demo_client.post("/unlock", data={"pin": "2468"})
    demo_client.post("/settings/pin/remove")
    demo_client.cookies.delete(UNLOCK_COOKIE)
    assert demo_client.get("/", follow_redirects=False).status_code == 200
    assert demo_client.get("/unlock", follow_redirects=False).headers["location"] == "/"
    post = demo_client.post("/unlock", data={"pin": "1"}, follow_redirects=False)
    assert post.headers["location"] == "/"


def test_activity_slides_the_unlock_window(demo_client: TestClient) -> None:
    set_pin(demo_client)
    response = demo_client.get("/")
    assert any(UNLOCK_COOKIE in c for c in response.headers.get_list("set-cookie"))
    locked = demo_client.post("/settings/lock", follow_redirects=False)
    cookies = [c for c in locked.headers.get_list("set-cookie") if UNLOCK_COOKIE in c]
    assert len(cookies) == 1  # only the delete; the middleware must not re-unlock


def test_forgot_pin_link_is_change_user(demo_client: TestClient) -> None:
    set_pin(demo_client)
    demo_client.cookies.delete(UNLOCK_COOKIE)
    assert "PIN bhool gaye? User badlo" in demo_client.get("/unlock").text


def test_demo_login_is_not_blocked_by_a_pin_another_visitor_set(client: TestClient) -> None:
    client.post("/onboarding/demo")
    set_pin(client)
    client.cookies.clear()  # a different judge's browser
    client.post("/onboarding/demo")
    assert client.get("/", follow_redirects=False).status_code == 200
    client.post("/settings/reset-demo")
    client.cookies.delete(UNLOCK_COOKIE)
    assert client.get("/", follow_redirects=False).status_code == 200  # reset cleared PIN

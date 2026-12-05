"""Contractor portal: his number sees only the hisaab karigars sent to that number."""

import datetime as dt
import re
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import Account, Contractor, ShareLink, Worker
from app.routers import parchi_link
from app.services.ratelimit import RateLimiter
from tests.auth_helpers import login, new_worker

SETH_PHONE = "9825012345"


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parchi_link, "limiter", RateLimiter(limit=10, window_s=600))


def rameshbhai(session: Session) -> Contractor:
    demo = session.exec(select(Worker).where(Worker.is_demo, Worker.mode == "karigar")).one()
    return session.exec(
        select(Contractor).where(Contractor.worker_id == demo.id, Contractor.name == "Rameshbhai")
    ).one()


def send_statement(client: TestClient, contractor_id: int) -> str:
    r = client.post(f"/share/{contractor_id}/send", data={"lang": "hinglish"},
                    follow_redirects=False)  # fmt: skip
    match = re.search(r"/p/([A-Za-z0-9_-]+)", unquote(r.headers["location"]))
    assert match
    return match.group(1)


def seth_logs_in(client: TestClient) -> None:
    client.cookies.clear()
    login(client, SETH_PHONE)
    client.post("/onboarding", data={"lang": "hinglish", "name": "Ramesh", "mode": "contractor"})


# --- Her side: the contact's number ---


def test_she_saves_and_clears_a_contact_number(demo_client: TestClient, session: Session) -> None:
    seth = rameshbhai(session)
    r = demo_client.post(f"/contractors/{seth.id}/phone", data={"phone": "098250 12345"},
                         follow_redirects=False)  # fmt: skip
    assert r.headers["location"] == f"/contractors/{seth.id}?phone=saved"
    session.refresh(seth)
    assert seth.phone == "+919825012345"
    page = demo_client.get(f"/contractors/{seth.id}?phone=saved").text
    assert "Number save ho gaya." in page and "+91 98250 12345" in page
    # WhatsApp now opens his chat directly.
    location = demo_client.post(f"/share/{seth.id}/send", data={"lang": "hinglish"},
                                follow_redirects=False).headers["location"]  # fmt: skip
    assert location.startswith("https://wa.me/919825012345?")
    bad = demo_client.post(f"/contractors/{seth.id}/phone", data={"phone": "12345"},
                           follow_redirects=False)  # fmt: skip
    assert bad.headers["location"].endswith("?phone=invalid")
    demo_client.post(f"/contractors/{seth.id}/phone", data={"phone": "  "})
    session.refresh(seth)
    assert seth.phone is None


def test_she_cannot_set_the_number_of_someone_in_another_book(
    client: TestClient, session: Session
) -> None:
    seth = rameshbhai(session)
    new_worker(client, "Asha")
    r = client.post(f"/contractors/{seth.id}/phone", data={"phone": SETH_PHONE})
    assert r.status_code == 404


# --- His side: the portal ---


def test_contractor_sees_statements_sent_to_his_number(
    demo_client: TestClient, session: Session
) -> None:
    seth = rameshbhai(session)
    demo_client.post(f"/contractors/{seth.id}/phone", data={"phone": SETH_PHONE})
    public_id = send_statement(demo_client, seth.id or 0)
    seth_logs_in(demo_client)
    page = demo_client.get("/c").text
    assert "Namaste, Ramesh" in page and "Sunita ben se" in page and "₹640" in page
    assert f'href="/p/{public_id}?lang=hinglish"' in page
    assert "Aapke jawab ka intezaar" in page
    # He answers on the same page the WhatsApp link opens.
    demo_client.post(f"/p/{public_id}/respond", data={"answer": "agreed"})
    assert "Aapne haan kaha" in demo_client.get("/c").text
    account = session.exec(select(Account).where(Account.phone == "+919825012345")).one()
    assert account.role == "contractor"
    assert session.exec(select(Worker).where(Worker.account_id == account.id)).first() is None


def test_other_numbers_see_nothing(demo_client: TestClient, session: Session) -> None:
    seth = rameshbhai(session)
    demo_client.post(f"/contractors/{seth.id}/phone", data={"phone": SETH_PHONE})
    send_statement(demo_client, seth.id or 0)
    demo_client.cookies.clear()
    login(demo_client, "9825099999")
    demo_client.post("/onboarding", data={"lang": "en", "name": "Other", "mode": "contractor"})
    page = demo_client.get("/c").text
    assert "Nothing yet." in page and "Sunita" not in page


def test_withdrawn_or_old_links_are_listed_but_not_opened(
    demo_client: TestClient, session: Session
) -> None:
    seth = rameshbhai(session)
    demo_client.post(f"/contractors/{seth.id}/phone", data={"phone": SETH_PHONE})
    public_id = send_statement(demo_client, seth.id or 0)
    link = session.exec(select(ShareLink).where(ShareLink.public_id == public_id)).one()
    link.expires_at = link.created_at - dt.timedelta(seconds=1)
    session.add(link)
    session.commit()
    seth_logs_in(demo_client)
    page = demo_client.get("/c").text
    assert "Yeh link purana ho gaya" in page and f"/p/{public_id}" not in page


def test_each_role_stays_in_its_own_portal(client: TestClient) -> None:
    seth_logs_in(client)
    assert client.get("/", follow_redirects=False).headers["location"] == "/c"
    assert client.get("/contractors", follow_redirects=False).headers["location"] == "/c"
    client.post("/logout")
    new_worker(client, "Asha")
    assert client.get("/c", follow_redirects=False).headers["location"] == "/"
    client.post("/logout")
    assert client.get("/c", follow_redirects=False).headers["location"] == "/onboarding"


def test_contractor_language_and_logout(client: TestClient) -> None:
    seth_logs_in(client)
    client.post("/c/language", data={"lang": "gu"})
    assert "તમને મોકલેલો હિસાબ" in client.get("/c").text
    client.post("/c/language", data={"lang": "klingon"})
    assert "તમને મોકલેલો હિસાબ" in client.get("/c").text
    client.post("/logout")
    assert client.get("/c", follow_redirects=False).headers["location"] == "/onboarding"

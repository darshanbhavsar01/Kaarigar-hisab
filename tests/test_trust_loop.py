"""Phase 8 trust loop: Digital Parchi link, agree / dispute, UPI claim, her-side badges."""

import datetime as dt
import json
import re
from decimal import Decimal as D
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import clock
from app.i18n import get_strings
from app.models import PaymentClaim, ReturnEntry, ShareLink, utcnow
from app.routers import parchi_link
from app.seed import reset_demo, seed_demo
from app.services import sharing, upi
from app.services.ledger_view import load_ledgers
from app.services.ratelimit import RateLimiter
from app.services.snapshot import (
    agreed_fingerprints,
    build_snapshot,
    snapshot_hash,
    snapshot_view,
)
from app.services.trust_view import acknowledgements

HX = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}
T = get_strings("hinglish")


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parchi_link, "limiter", RateLimiter(limit=10, window_s=600))


def send(client: TestClient, contractor_id: int = 1, lang: str = "hinglish") -> str:
    """Tap Send on the share page; returns the new public id from the WhatsApp text."""
    r = client.post(f"/share/{contractor_id}/send", data={"lang": lang}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://wa.me/")
    match = re.search(r"/p/([A-Za-z0-9_-]+)", unquote(r.headers["location"]))
    assert match
    return match.group(1)


def link_row(session: Session, public_id: str) -> ShareLink:
    session.expire_all()
    row = session.exec(select(ShareLink).where(ShareLink.public_id == public_id)).one()
    return row


# --- Snapshot, UPI, rate limit (pure) ---


def test_snapshot_is_stable_and_hash_changes_with_numbers(session: Session) -> None:
    worker = seed_demo(session)
    assert worker.id is not None
    ramesh = load_ledgers(session, worker.id)[0]
    snap = build_snapshot(ramesh, "Sunita ben")
    assert snap["totals"]["due"] == "640.00"
    assert snapshot_hash(snap) == snapshot_hash(json.loads(json.dumps(snap)))
    view = snapshot_view(snap)
    assert view.due == D("640") and view.contractor == "Rameshbhai"
    assert set(agreed_fingerprints(snap)) == {b.id for b in ramesh.batches}
    changed = {**snap, "totals": {**snap["totals"], "due": "600.00"}}
    assert snapshot_hash(changed) != snapshot_hash(snap)


def test_upi_uri_encodes_and_formats_amount() -> None:
    uri = upi.upi_uri("sunita@okbank", "Sunita ben", D("640"), "Kaarigar Hisaab Ramesh", "ab-_9")
    assert uri == (
        "upi://pay?pa=sunita@okbank&pn=Sunita%20ben&am=640.00&cu=INR"
        "&tn=Kaarigar%20Hisaab%20Ramesh&tr=ab9"
    )
    assert "am=2.50" in upi.upi_uri("ab@bank", "A", D("2.5"), "n", "r")
    with pytest.raises(ValueError):
        upi.upi_uri("not-a-vpa", "A", D("1"), "n", "r")
    with pytest.raises(ValueError):
        upi.upi_uri("a@bank", "A", D("0"), "n", "r")
    assert upi.qr_svg(uri).startswith("<svg")


def test_rate_limiter_window() -> None:
    now = [0.0]
    limiter = RateLimiter(limit=2, window_s=10, clock=lambda: now[0])
    assert limiter.allow("k") and limiter.allow("k") and not limiter.allow("k")
    assert limiter.allow("other")
    now[0] = 11
    assert limiter.allow("k")


# --- Link lifecycle ---


def test_share_page_previews_link_without_creating_one(
    demo_client: TestClient, session: Session
) -> None:
    html = demo_client.get("/share/1").text
    assert "Dekhiye aur" in html and "/p/…" in html and T["full_text_toggle"] in html
    assert session.exec(select(ShareLink)).first() is None  # nothing until she taps Send


def test_counterparty_sees_snapshot_and_agrees_once(
    demo_client: TestClient, session: Session
) -> None:
    pid = send(demo_client)
    page = demo_client.get(f"/p/{pid}")
    assert page.status_code == 200 and page.headers["x-robots-tag"] == "noindex, nofollow"
    assert "Sunita ben ka hisaab" in page.text and "₹640" in page.text
    assert T["p_agree"] in page.text and "upi://pay?pa=sunitaben@okbank" in page.text
    assert link_row(session, pid).first_viewed_at is not None

    r = demo_client.post(f"/p/{pid}/respond", data={"answer": "agreed"}, follow_redirects=False)
    assert r.status_code == 303
    demo_client.post(f"/p/{pid}/respond", data={"answer": "disputed", "reasons": ["rate"]})
    row = link_row(session, pid)
    assert row.response == "agreed" and row.reasons_json is None  # second answer refused
    assert "Aapne" in demo_client.get(f"/p/{pid}").text


def test_her_side_toast_reply_and_badges(demo_client: TestClient, session: Session) -> None:
    pid = send(demo_client)
    demo_client.post(f"/p/{pid}/respond", data={"answer": "agreed"})
    home = demo_client.get("/").text
    assert home.count("Rameshbhai ne hisaab maana ✓") == 1  # the toast; replies list below
    assert "Rameshbhai ne hisaab maana ✓" in demo_client.get("/activity").text
    assert "Rameshbhai ne hisaab maana ✓" not in demo_client.get("/").text  # toast once
    assert "Rameshbhai ne hisaab maana ✓" in demo_client.get("/activity").text  # still listed
    detail = demo_client.get("/contractors/1").text
    assert T["badge_verified"] in detail and T["badge_changed"] not in detail

    # A new entry on an agreed batch drops its badge to "changed since agreed".
    batch_id = load_ledgers(session, 1)[0].batches[-1].id
    session.add(ReturnEntry(batch_id=batch_id, pieces_returned=5, date=clock.today()))
    session.commit()
    assert T["badge_changed"] in demo_client.get("/contractors/1").text


def test_dispute_reasons_reach_her_home(demo_client: TestClient) -> None:
    pid = send(demo_client, lang="en")
    page = demo_client.get(f"/p/{pid}").text
    assert "Yes, correct" in page  # opens in the language she sent it in
    data = {"answer": "disputed", "reasons": ["rate", "bogus"], "note": " paid  cash too "}
    demo_client.post(f"/p/{pid}/respond", data=data)
    assert "Your difference was sent" in demo_client.get(f"/p/{pid}").text
    home = demo_client.get("/").text
    assert "Rameshbhai ne fark bataya: Bhaav alag hai, &#34;paid cash too&#34;" in home


def test_unknown_expired_and_revoked_links_are_friendly_404(
    demo_client: TestClient, session: Session
) -> None:
    assert demo_client.get("/p/nope").status_code == 404
    assert T["p_gone_title"] in demo_client.get("/p/nope").text
    pid = send(demo_client)
    row = link_row(session, pid)
    row.expires_at = utcnow() - dt.timedelta(minutes=1)
    session.add(row)
    session.commit()
    assert demo_client.get(f"/p/{pid}").status_code == 404
    assert demo_client.post(f"/p/{pid}/respond", data={"answer": "agreed"}).status_code == 404
    assert demo_client.post(f"/p/{pid}/paid", data={}).status_code == 404
    pid2 = send(demo_client)
    row2 = link_row(session, pid2)
    row2.revoked_at = utcnow()
    session.add(row2)
    session.commit()
    assert demo_client.get(f"/p/{pid2}").status_code == 404


def test_bad_answer_and_rate_limit(demo_client: TestClient) -> None:
    pid = send(demo_client)
    assert demo_client.post(f"/p/{pid}/respond", data={"answer": "maybe"}).status_code == 404
    codes = [demo_client.post(f"/p/{pid}/paid", data={}).status_code for _ in range(12)]
    assert codes[-1] == 429


# --- UPI claim -> her confirm sheet -> due drops ---


def test_upi_claim_confirmed_through_her_confirm_sheet(
    demo_client: TestClient, session: Session
) -> None:
    demo_client.post("/settings/upi", data={"upi_id": "sunita@okbank"})
    pid = send(demo_client)
    page = demo_client.get(f"/p/{pid}").text
    assert "upi://pay?pa=sunita@okbank" in page and "am=640.00" in page and "<svg" in page

    demo_client.post(f"/p/{pid}/paid", data={"utr": "4123 5678-9012"})
    demo_client.post(f"/p/{pid}/paid", data={"utr": "again"})  # one open claim at a time
    claims = session.exec(select(PaymentClaim)).all()
    assert len(claims) == 1 and claims[0].utr == "412356789012" and claims[0].amount == D("640")
    assert T["p_claim_done"].format(worker="Sunita ben") in demo_client.get(f"/p/{pid}").text

    home = demo_client.get("/").text
    assert "Rameshbhai: ₹640 bheja (UTR 412356789012). Mila?" in home
    sheet = demo_client.post(f"/claims/{claims[0].id}/review", headers=HX).text
    token = re.search(r'name="token" value="([^"]+)"', sheet)
    assert token and "₹640" in sheet
    assert session.exec(select(PaymentClaim)).one().status == "open"  # nothing saved yet

    saved = demo_client.post("/compose/confirm", data={"token": token.group(1)}, headers=HX)
    assert saved.status_code == 204
    session.expire_all()
    assert session.exec(select(PaymentClaim)).one().status == "confirmed"
    assert "upi://" not in demo_client.get(f"/p/{pid}").text  # nothing due any more
    assert "Mila?" not in demo_client.get("/").text


def test_claim_dismiss_and_foreign_claims(demo_client: TestClient, session: Session) -> None:
    demo_client.post("/settings/upi", data={"upi_id": "sunita@okbank"})
    pid = send(demo_client)
    demo_client.post(f"/p/{pid}/paid", data={})
    claim = session.exec(select(PaymentClaim)).one()
    assert claim.utr is None
    assert demo_client.post("/claims/999/review", headers=HX).status_code == 404
    demo_client.post(f"/claims/{claim.id}/dismiss")
    session.expire_all()
    assert session.exec(select(PaymentClaim)).one().status == "dismissed"
    assert not sharing.dismiss_claim(session, 1, claim.id or 0)


def test_no_upi_block_when_settled(demo_client: TestClient) -> None:
    demo_client.post("/settings/upi", data={"upi_id": "sunita@okbank"})
    pid = send(demo_client, contractor_id=2)  # Sethji: settled in the demo
    page = demo_client.get(f"/p/{pid}").text
    assert "upi://" not in page and "Maine bhej diya" not in page


def test_send_unknown_contractor_404(demo_client: TestClient) -> None:
    assert demo_client.post("/share/999/send", data={}).status_code == 404


# --- Pramaan and demo reset ---


def test_acknowledgement_for_pramaan_and_pdf(demo_client: TestClient, session: Session) -> None:
    assert acknowledgements(session, 1) == []
    pid = send(demo_client)
    demo_client.post(f"/p/{pid}/respond", data={"answer": "agreed"})
    session.expire_all()
    (ack,) = acknowledgements(session, 1)
    assert ack.contractor == "Rameshbhai" and ack.acknowledged == ack.earned
    assert ack.agreed_on == clock.today()
    assert demo_client.get("/earnings/pramaan.pdf").content.startswith(b"%PDF")


def test_demo_reset_clears_links_and_claims(demo_client: TestClient, session: Session) -> None:
    demo_client.post("/settings/upi", data={"upi_id": "sunita@okbank"})
    pid = send(demo_client)
    demo_client.post(f"/p/{pid}/paid", data={})
    reset_demo(session)
    assert session.exec(select(ShareLink)).first() is None
    assert session.exec(select(PaymentClaim)).first() is None

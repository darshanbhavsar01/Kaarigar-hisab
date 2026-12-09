"""Screens render, show the demo numbers, and route unknown visitors to onboarding."""

from fastapi.testclient import TestClient

from app.web import COOKIE
from tests.auth_helpers import login


def test_no_cookie_redirects_to_onboarding(client: TestClient) -> None:
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/onboarding"


def test_htmx_request_without_cookie_gets_hx_redirect(client: TestClient) -> None:
    response = client.get("/contractors", headers={"HX-Request": "true"})
    assert response.headers["HX-Redirect"] == "/onboarding"


def test_tampered_cookie_redirects(client: TestClient) -> None:
    client.cookies.set(COOKIE, "1.forged")
    assert client.get("/", follow_redirects=False).status_code == 303


def test_onboarding_language_cards(client: TestClient) -> None:
    html = client.get("/onboarding").text
    for native in ("ગુજરાતી", "हिंदी", "Hinglish"):
        assert native in html
    assert "તમારી ભાષા પસંદ કરો" in html


def test_onboarding_creates_worker_with_empty_home(client: TestClient) -> None:
    login(client, lang="gu")
    assert "તમારું નામ શું છે?" in client.get("/onboarding/name?lang=gu").text
    response = client.post("/onboarding", data={"lang": "gu", "name": "  Meena   ben "})
    assert response.status_code == 200
    assert "નમસ્તે, Meena ben" in response.text
    assert "હજી કંઈ નથી" in response.text  # empty state
    assert "₹0" in response.text


def test_onboarding_rejects_blank_name_and_bad_language(client: TestClient) -> None:
    login(client)
    response = client.post(
        "/onboarding", data={"lang": "xx", "name": "   "}, follow_redirects=False
    )
    assert response.headers["location"] == "/onboarding/name?lang=hinglish"


def test_demo_home_shows_total_due_and_alerts(demo_client: TestClient) -> None:
    html = demo_client.get("/").text
    assert "Namaste, Sunita ben" in html
    assert "Aapke baaki paise" in html
    assert "₹640" in html
    # Home shows each alert as one short line; the full sentence is on the sheth's page.
    assert "Rameshbhai: 20 reject piece ka maal nahi mila" in html
    assert "Rameshbhai: bhaav ghata ₹3.00 → ₹2.50" in html


def test_contractors_page_and_htmx_search(demo_client: TestClient) -> None:
    html = demo_client.get("/contractors").text
    assert html.index("Rameshbhai") < html.index("Sethji")
    assert "Khatra" in html and "Hisaab saaf" in html
    partial = demo_client.get("/contractors?q=seth", headers={"HX-Request": "true"}).text
    assert "<html" not in partial and "Sethji" in partial and "Rameshbhai" not in partial
    none = demo_client.get("/contractors?q=zzz", headers={"HX-Request": "true"}).text
    assert "Koi seth nahi mila" in none


def test_contractor_detail_page(demo_client: TestClient) -> None:
    html = demo_client.get("/contractors/1").text
    for expected in ("₹640 dene baaki", "₹1,340", "₹700", "₹2.50", "Rate ghata: ₹3.00 → ₹2.50",
                     "20 reject piece ka maal abhi wapas nahi mila"):  # fmt: skip
        assert expected in html
    assert "4.7%" not in html  # her side shows counts, never a rejection percentage
    assert demo_client.get("/contractors/999").status_code == 404


def test_earnings_and_settings_pages(demo_client: TestClient) -> None:
    assert "Kamai" in demo_client.get("/earnings").text
    assert "Bhasha" in demo_client.get("/settings").text


def test_switch_language_to_gujarati(demo_client: TestClient) -> None:
    demo_client.post("/settings/language", data={"lang": "gu"})
    assert "તમારા બાકી પૈસા" in demo_client.get("/").text
    demo_client.post("/settings/language", data={"lang": "klingon"})
    assert "તમારા બાકી પૈસા" in demo_client.get("/").text


def test_logout_forgets_worker(demo_client: TestClient) -> None:
    response = demo_client.post("/settings/logout", follow_redirects=False)
    assert response.headers["location"] == "/onboarding"
    demo_client.cookies.clear()
    assert demo_client.get("/", follow_redirects=False).status_code == 303


def test_cookie_for_deleted_worker_redirects(client: TestClient) -> None:
    from app.web import _serializer

    client.cookies.set(COOKIE, _serializer().dumps(999))
    assert client.get("/", follow_redirects=False).headers["location"] == "/onboarding"

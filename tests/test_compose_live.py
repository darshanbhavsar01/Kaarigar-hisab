"""Live demo rehearsal through the real LLM chain. Run: pytest -m live -k demo"""

import re

import pytest
from fastapi.testclient import TestClient

HOME = {"HX-Request": "true", "HX-Current-URL": "http://testserver/"}


def _token(html: str) -> str:
    match = re.search(r'name="token" value="([^"]+)"', html)
    assert match, html
    return match.group(1)


@pytest.mark.live
def test_demo_script_live(demo_client: TestClient) -> None:
    # Step 2: new batch, said in Gujarati-Hinglish, item named so no ask-back.
    step2 = "Rameshbhai pase thi 200 piece aari embroidery lidha, 3 rupiya bhaav"
    sheet = demo_client.post("/compose", data={"text": step2}, headers=HOME).text
    assert "Maal liya" in sheet and "₹3.00" in sheet and "200" in sheet
    saved = demo_client.post("/compose/confirm", data={"token": _token(sheet)}, headers=HOME)
    assert saved.status_code == 204

    # Step 3: messy return with a self-correction and a rejection.
    step3 = "200... nahi 180 wapas diye, 20 reject, maal wapas nahi diya"
    sheet = demo_client.post("/compose", data={"text": step3}, headers=HOME).text
    assert "Kaam wapas diya" in sheet and "180" in sheet and "(200 baaki)" in sheet
    assert "20 reject piece ka maal wapas nahi mila" in sheet

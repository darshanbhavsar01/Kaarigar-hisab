"""Live smoke test: every configured provider returns valid JSON. Run: pytest -m live"""

import pytest
from pydantic import BaseModel

from app.ai.llm import build_providers
from app.ai.providers import QuotaError
from app.config import get_settings


class Pieces(BaseModel):
    pieces: int


@pytest.mark.live
@pytest.mark.parametrize("provider", build_providers(get_settings()), ids=lambda p: p.label)
def test_provider_extracts_pieces(provider) -> None:
    try:
        text = provider.generate(
            "Extract the number of pieces as JSON.", "Aaj 180 piece wapas diye", Pieces
        )
    except QuotaError:
        pytest.skip(f"{provider.label}: free-tier quota used up for today")
    assert Pieces.model_validate_json(text).pieces == 180

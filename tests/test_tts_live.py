"""Live: the first working TTS provider returns playable WAV. Run: pytest -m live -k tts"""

import io
import wave
from pathlib import Path

import pytest

from app.ai.tts import Speaker, build_tts_providers
from app.config import get_settings


@pytest.mark.live
def test_tts_speaks_gujarati(tmp_path: Path) -> None:
    speaker = Speaker(build_tts_providers(get_settings()), tmp_path, cooldown_s=60)
    audio = speaker.audio("રમેશભાઈના 640 રૂપિયા બાકી છે.", "gu")
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getnframes() / w.getframerate() > 1.0  # at least a second of speech
    assert len(list(tmp_path.glob("*.wav"))) == 1

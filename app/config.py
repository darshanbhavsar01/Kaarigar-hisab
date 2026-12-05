"""Runtime settings (from env vars / `.env`) and fixed business tables."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Contractor-level and batch-level rejection share that raises the red flag.
REJECTION_ALERT_THRESHOLD = Decimal("0.10")


@dataclass(frozen=True)
class WageRate:
    """A minimum daily wage benchmark valid from `start` to `end` inclusive."""

    region: str
    skill: str
    daily: Decimal
    start: date
    end: date


# Gujarat Zone I minimum wage (basic + special allowance), shown as a benchmark only.
# Add a new row when the next notification comes out; never edit past rows.
WAGE_TABLE: tuple[WageRate, ...] = (
    WageRate(
        "Gujarat Zone I", "unskilled", Decimal("524.50"), date(2026, 10, 1), date(2027, 3, 31)
    ),
    WageRate(
        "Gujarat Zone I", "semi_skilled", Decimal("534.50"), date(2026, 10, 1), date(2027, 3, 31)
    ),
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    # Signs the confirm-sheet token so a parsed event cannot be tampered with before saving.
    secret_key: str = "dev-only-change-me"
    database_url: str = "sqlite:///./data/kaarigar.db"
    seed_demo_data: bool = True

    # Vertex AI Gemini (no key: Cloud Run's service account, billed to the GCP project).
    # Tried first when set; the AI Studio keys and Groq stay as the fallback chain.
    gcp_project: str = ""
    vertex_location: str = "global"

    # LLM failover: primary key x models, then secondary key x models, then Groq.
    gemini_api_key_primary: str = ""
    gemini_api_key_secondary: str = ""
    gemini_models: str = "gemini-2.5-flash,gemini-3-flash-preview,gemini-3.1-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_stt_model: str = "whisper-large-v3"
    # The small "no Wispr Flow? speak here" recorder; off for the demo and the video.
    in_app_mic: bool = True
    # Healthy Flash answers take 1.5-3 s; a model that is slower is usually stuck.
    llm_timeout_s: float = 6.0
    # Caps total wait across failovers so she never stares at a spinner too long.
    llm_total_budget_s: float = 20.0
    llm_cooldown_s: float = 60.0
    # Reading a photo (a parchi, or a register page of up to 10 rows) takes longer than
    # one sentence, so photos get their own, longer limits.
    vision_timeout_s: float = 25.0
    vision_total_budget_s: float = 45.0

    # Speech: Gemini TTS on the AI Studio keys (secondary key first, to spread quota);
    # Cloud TTS only once GCP billing is on.
    tts_models: str = (
        "gemini-3.8-flash-lite-tts,gemini-3.1-flash-tts-preview,gemini-2.5-flash-preview-tts"
    )
    tts_voice: str = "Kore"
    cloud_tts_enabled: bool = False
    tts_cache_dir: str = "tts_cache"

    # Organiser view is off unless an access code is configured.
    organiser_code: str = ""

    # Phone login. "console" logs the code (and shows it on screen when APP_ENV=local);
    # "twilio" sends it with Twilio Verify by WhatsApp or SMS.
    otp_provider: str = "console"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_verify_service_sid: str = ""
    # Channels offered on the login screen, first one preselected.
    otp_channels: str = "whatsapp,sms"
    # Cost guard: codes sent across all users per UTC day (each one costs money).
    otp_daily_cap: int = 500
    # Comma-separated +91 numbers that log in to /admin. Removing a number here takes
    # admin rights away on the next request.
    admin_phones: str = ""
    session_days: int = 90
    admin_session_hours: int = 8

    @property
    def otp_channel_list(self) -> list[str]:
        allowed = {"whatsapp", "sms"}
        return [c.strip() for c in self.otp_channels.split(",") if c.strip() in allowed] or ["sms"]

    @property
    def admin_phone_set(self) -> set[str]:
        from app.auth.phones import normalise_phone

        phones = (normalise_phone(p) for p in self.admin_phones.split(","))
        return {p for p in phones if p}

    @property
    def ai_ready(self) -> bool:
        """True when at least one LLM key is set; without it voice entry cannot work."""
        return bool(
            self.gcp_project
            or self.gemini_api_key_primary
            or self.gemini_api_key_secondary
            or self.groq_api_key
        )

    @property
    def voice_ready(self) -> bool:
        """True when some TTS provider can speak (Cloud TTS or a Gemini key)."""
        return self.cloud_tts_enabled or bool(
            self.gcp_project or self.gemini_api_key_primary or self.gemini_api_key_secondary
        )

    @property
    def gemini_model_list(self) -> list[str]:
        return [m.strip() for m in self.gemini_models.split(",") if m.strip()]

    @property
    def tts_model_list(self) -> list[str]:
        return [m.strip() for m in self.tts_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

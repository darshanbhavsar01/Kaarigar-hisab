"""Runtime settings, loaded from environment variables (and `.env` locally)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    # Signs the confirm-sheet token so a parsed event cannot be tampered with before saving.
    secret_key: str = "dev-only-change-me"
    database_url: str = "sqlite:///./data/kaarigar.db"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_timeout_s: float = 8.0
    seed_demo_data: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()

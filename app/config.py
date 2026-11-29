"""Runtime settings, loaded from environment variables (and `.env` locally)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"
    # Signs the confirm-sheet token so a parsed event cannot be tampered with before saving.
    secret_key: str = "dev-only-change-me"
    database_url: str = "sqlite:///./data/kaarigar.db"
    seed_demo_data: bool = True

    # LLM failover: primary key x models, then secondary key x models, then Groq.
    gemini_api_key_primary: str = ""
    gemini_api_key_secondary: str = ""
    gemini_models: str = "gemini-2.5-flash,gemini-3-flash-preview,gemini-3.1-flash-lite"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    llm_timeout_s: float = 8.0
    # Caps total wait across failovers so she never stares at a spinner too long.
    llm_total_budget_s: float = 20.0
    llm_cooldown_s: float = 60.0

    @property
    def gemini_model_list(self) -> list[str]:
        return [m.strip() for m in self.gemini_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

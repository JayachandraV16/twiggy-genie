"""All settings come from environment variables (or a local .env file)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# .env sits at the repo root, two folders above this file, wherever we run from.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # Neon connection string, e.g. postgresql+psycopg://user:pass@host/db?sslmode=require
    database_url: str = "sqlite+pysqlite:///./dev.db"

    # LLM settings (used from step 9)
    gemini_model: str = "gemini-2.5-flash-lite"
    groq_model: str = "llama-3.3-70b-versatile"

    # Signing key for short-lived Genie tokens (step 6). Must be set in production.
    secret_key: str = "dev-only-change-me"

    # Opening-hours enforcement is a setting (see ARCHITECTURE.md "Open").
    enforce_opening_hours: bool = True

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")


settings = Settings()

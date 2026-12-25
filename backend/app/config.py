"""All settings come from environment variables (or a local .env file)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# .env sits at the repo root, two folders above this file, wherever we run from.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # Neon connection string, e.g. postgresql+psycopg://user:pass@host/db?sslmode=require
    database_url: str = "sqlite+pysqlite:///./dev.db"

    # LLM settings (used from step 9)
    gemini_model: str = "gemini-3.5-flash-lite"  # free tier: 15 per minute, 500 per day. 3.1 timed out or gave 503 in 5 of 8 calls.
    # Backups tried in order when the main model fails or hits its limit. Each model has its own free limit.
    # Checked on Fri 25 Dec with one tool call each: 3.1-flash-lite 1.4s, 3-flash-preview 1.5s, 3.6-flash 7s.
    gemini_fallback_models: str = "gemini-3.1-flash-lite,gemini-3-flash-preview,gemini-3.6-flash"
    # Free-tier limits as name=requests_per_minute/requests_per_day. Only the two that Jay read in AI Studio on Thu 24.
    # A model that is not listed is not tracked (the reactive skip after a 429 still protects it). Add the others
    # when their limits are known. We stay under 80% of a limit when another model is free.
    gemini_limits: str = "gemini-3.5-flash-lite=15/500,gemini-3.1-flash-lite=15/500"
    groq_model: str = "openai/gpt-oss-120b"
    # What an order costs on top of the dishes. All 0 for now (Jay's decision on Fri 25 Dec): payable = the item sum.
    gst_percent: float = 0
    delivery_fee: int = 0
    platform_fee: int = 0
    discount_percent: float = 0  # llama-3.3-70b-versatile was retired by Groq
    # Where Genie reaches our own /mcp. Empty means http://127.0.0.1:$PORT/mcp (the loopback on Render).
    mcp_url: str = ""
    gemini_api_key: str = ""
    groq_api_key: str = ""

    # Signing key for short-lived Genie tokens (step 6). Must be set in production.
    secret_key: str = "dev-only-change-me"  # keep equal to DEV_SECRET below

    # Opening-hours enforcement is a setting (see ARCHITECTURE.md "Open").
    enforce_opening_hours: bool = True

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")


DEV_SECRET = "dev-only-change-me"


def check_production(s: Settings, env: dict) -> None:
    """Refuse to start on Render with the dev secret or the SQLite fallback.

    Render sets RENDER=true on every service. Anywhere else this does nothing.
    """
    if not env.get("RENDER"):
        return
    if s.secret_key == DEV_SECRET or len(s.secret_key) < 32:
        raise RuntimeError("SECRET_KEY is missing or too short (use 32+ random characters).")
    if s.database_url.startswith("sqlite"):
        raise RuntimeError("DATABASE_URL is not set: refusing to use SQLite in production.")


settings = Settings()

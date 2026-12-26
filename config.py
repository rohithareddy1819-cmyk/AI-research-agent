"""Application configuration and secure environment variable loading.

API keys are read strictly from environment variables (or a local `.env` file
loaded via python-dotenv). Secrets are never hardcoded or logged.
"""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "research_history.db"

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_REQUEST_TIMEOUT = 15

# Known placeholder values that should be treated as "not configured".
_PLACEHOLDER_VALUES = {
    "",
    "your_gemini_api_key_here",
    "your_api_key_here",
    "paste_your_key_here",
    "replace_me",
}

# Load variables from local .env file if present (never overrides real OS env vars).
load_dotenv(dotenv_path=ENV_FILE, override=False)


def reload_env() -> None:
    """Re-read the local `.env` file (useful after a user updates their key)."""
    load_dotenv(dotenv_path=ENV_FILE, override=True)


def get_gemini_api_key() -> str:
    """Return the configured Gemini API key, or an empty string if unset/placeholder."""
    for var_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        raw = os.getenv(var_name, "").strip()
        if raw and raw.lower() not in _PLACEHOLDER_VALUES:
            return raw
    return ""


def is_gemini_key_configured() -> bool:
    """Return True if a non-placeholder Gemini API key is present."""
    return bool(get_gemini_api_key())


def get_gemini_key_status() -> dict[str, object]:
    """Return safe diagnostic info about key configuration without revealing the key."""
    env_exists = ENV_FILE.exists()
    for var_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        raw = os.getenv(var_name, "").strip()
        if raw and raw.lower() not in _PLACEHOLDER_VALUES:
            return {
                "configured": True,
                "source_variable": var_name,
                "env_file_exists": env_exists,
                "key_length": len(raw),
            }
    return {
        "configured": False,
        "source_variable": None,
        "env_file_exists": env_exists,
        "key_length": 0,
    }


def get_gemini_model() -> str:
    """Return the configured Gemini model name."""
    model = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
    return model or DEFAULT_GEMINI_MODEL


def get_request_timeout() -> int:
    """Return HTTP timeout (seconds) for live research API calls, clamped safely."""
    raw = os.getenv("REQUEST_TIMEOUT_SECONDS", str(DEFAULT_REQUEST_TIMEOUT)).strip()
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_REQUEST_TIMEOUT
    return max(5, min(60, value))


def ensure_data_dir() -> Path:
    """Ensure the local data directory exists for SQLite storage."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR

"""Application settings, read from environment variables.

Environment variables are the source of truth. For local development the
repo-root ``.env`` is loaded as a *fallback* (``override=False``): a variable
already set in the environment always wins.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent

DEFAULT_DB_PATH = REPO_ROOT / "db" / "finally.db"
DEFAULT_STATIC_DIR = BACKEND_DIR / "static"
DEFAULT_SNAPSHOT_INTERVAL_SECONDS = 30.0

_dotenv_loaded = False


def load_env_file() -> None:
    """Load the repo-root ``.env`` once, never overriding real env vars."""
    global _dotenv_loaded
    if _dotenv_loaded:
        return
    _dotenv_loaded = True
    env_file = REPO_ROOT / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)


def _env_str(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() == "true"


def _env_positive_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Invalid %s=%r; using %s", name, raw, default)
        return default
    if not math.isfinite(value) or value <= 0:
        logger.warning("%s=%r must be a positive number; using %s", name, raw, default)
        return default
    return value


@dataclass(frozen=True)
class Settings:
    db_path: str
    static_dir: str
    openrouter_api_key: str | None
    llm_mock: bool
    snapshot_interval_seconds: float

    @property
    def llm_configured(self) -> bool:
        return bool(self.openrouter_api_key)


def get_settings() -> Settings:
    """Build settings from the current environment (cheap; call as needed).

    Reads the environment on every call, so tests can ``monkeypatch.setenv``.
    """
    load_env_file()
    return Settings(
        db_path=_env_str("FINALLY_DB_PATH") or str(DEFAULT_DB_PATH),
        static_dir=_env_str("FINALLY_STATIC_DIR") or str(DEFAULT_STATIC_DIR),
        openrouter_api_key=_env_str("OPENROUTER_API_KEY"),
        llm_mock=_env_bool("LLM_MOCK"),
        snapshot_interval_seconds=_env_positive_float(
            "SNAPSHOT_INTERVAL_SECONDS", DEFAULT_SNAPSHOT_INTERVAL_SECONDS
        ),
    )

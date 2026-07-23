"""Centralised configuration & secure credential isolation.

This module is the *only* place that reads secrets from the environment.
No API key, local path, or proxy URL is ever hard-coded: every credential
is pulled from the runtime environment (optionally surfaced through a
private ``.env`` file that is **never** tracked by Git).

If any required credential is missing the application refuses to start,
raising :class:`ConfigurationError` with a descriptive message so the
operator knows exactly what to fix.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

try:  # python-dotenv is an optional convenience for local development.
    from dotenv import load_dotenv

    load_dotenv()  # safe no-op if no .env file is present.
except Exception:  # pragma: no cover - dotenv is in requirements but be defensive.
    pass


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
BASE_DIR: Path = Path(__file__).resolve().parent

# Default SQLite database location (resolved lazily so tests can override it).
DEFAULT_DB_PATH: Path = BASE_DIR / "data" / "automation.db"

# Local ledger file used by the "append_to_ledger" action node.
DEFAULT_LEDGER_PATH: Path = BASE_DIR / "data" / "ledger.jsonl"


class ConfigurationError(RuntimeError):
    """Raised when a mandatory configuration value is missing or invalid."""


class Settings:
    """Strongly-typed view of the application configuration.

    Instantiating :class:`Settings` performs full validation.  Any missing
    *required* value raises :class:`ConfigurationError` immediately, which
    makes the failure loud and descriptive at launch time rather than at the
    first request.
    """

    # --- required secrets -------------------------------------------------- #
    zcode_proxy_url: str
    zcode_api_key: str

    # --- core tunables (have sane defaults) ------------------------------- #
    app_name: str
    environment: str
    port: int
    host: str

    database_url: str

    # --- AI brain ---------------------------------------------------------- #
    ai_model: str
    ai_temperature: float
    ai_max_tokens: int
    ai_timeout: float

    # --- background task runner / resilience ------------------------------ #
    retry_max_attempts: int
    retry_initial_backoff: float
    retry_max_backoff: float
    retry_jitter: float

    # --- HTTP node defaults ----------------------------------------------- #
    http_timeout: float

    # --- shell node guard rails ------------------------------------------- #
    allow_shell_commands: bool
    shell_blocked_patterns: List[str]

    # --- local credential vault ------------------------------------------ #
    credentials_secret: str

    # ------------------------------------------------------------------ #
    def __init__(self) -> None:
        # Secrets — REQUIRED ------------------------------------------------
        self.zcode_proxy_url = self._require(
            "ZCODE_PROXY_URL",
            "The ZCode/GLM-5.2 proxy base URL (OpenAI-compatible endpoint).",
        )
        self.zcode_api_key = self._require(
            "ZCODE_API_KEY",
            "Your private ZCode/GLM-5.2 API key.",
        )

        # Core tunables ----------------------------------------------------
        self.app_name = os.getenv("APP_NAME", "ai-automation-platform")
        self.environment = os.getenv("ENVIRONMENT", "development")
        self.port = self._as_int("PORT", 8000)
        self.host = os.getenv("HOST", "0.0.0.0")

        # Database ---------------------------------------------------------
        # If DATABASE_URL is provided we honour it verbatim, otherwise we
        # build a default SQLite path under ./data and ensure the dir exists.
        db_url = os.getenv("DATABASE_URL")
        if not db_url:
            DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            db_url = f"sqlite+aiosqlite:///{DEFAULT_DB_PATH.as_posix()}"
        self.database_url = db_url

        # AI brain ---------------------------------------------------------
        self.ai_model = os.getenv("AI_MODEL", "glm-5.2")
        self.ai_temperature = self._as_float("AI_TEMPERATURE", 0.2)
        self.ai_max_tokens = self._as_int("AI_MAX_TOKENS", 1024)
        self.ai_timeout = self._as_float("AI_TIMEOUT", 60.0)

        # Resilience -------------------------------------------------------
        self.retry_max_attempts = self._as_int("RETRY_MAX_ATTEMPTS", 5)
        self.retry_initial_backoff = self._as_float("RETRY_INITIAL_BACKOFF", 0.5)
        self.retry_max_backoff = self._as_float("RETRY_MAX_BACKOFF", 30.0)
        self.retry_jitter = self._as_float("RETRY_JITTER", 0.1)

        # HTTP node --------------------------------------------------------
        self.http_timeout = self._as_float("HTTP_TIMEOUT", 15.0)

        # Shell guard rails ------------------------------------------------
        self.allow_shell_commands = os.getenv(
            "ALLOW_SHELL_COMMANDS", "false"
        ).strip().lower() in {"1", "true", "yes", "on"}
        self.shell_blocked_patterns = [
            p.strip()
            for p in os.getenv(
                "SHELL_BLOCKED_PATTERNS",
                # Anything that mutates state across the network or filesystem
                # in a destructive way is blocked by default for safety.
                "rm -rf ; mkfs ; dd if= ; :(){:|:&};: ; shutdown ; reboot ;",
            ).split(";")
            if p.strip()
        ]

        # Credential vault -------------------------------------------------
        # Optional but strongly recommended in production. If omitted, the
        # API key is used as a local-only fallback so credentials are still
        # not stored as plain JSON values.
        self.credentials_secret = os.getenv("CREDENTIALS_SECRET", self.zcode_api_key).strip()

    # ------------------------------------------------------------------ #
    # helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def _require(name: str, hint: str) -> str:
        value = os.getenv(name)
        if value is None or value.strip() == "":
            raise ConfigurationError(
                f"Missing required environment variable '{name}'.\n"
                f"  -> {hint}\n"
                f"  Copy .env.example to .env and fill in the value, or export "
                f"it in your shell before launching the application."
            )
        return value.strip()

    @staticmethod
    def _as_int(name: str, default: int) -> int:
        raw = os.getenv(name)
        if raw is None or raw.strip() == "":
            return default
        try:
            return int(raw)
        except ValueError:
            raise ConfigurationError(
                f"Environment variable '{name}' must be an integer, got: {raw!r}"
            )

    @staticmethod
    def _as_float(name: str, default: float) -> float:
        raw = os.getenv(name)
        if raw is None or raw.strip() == "":
            return default
        try:
            return float(raw)
        except ValueError:
            raise ConfigurationError(
                f"Environment variable '{name}' must be a number, got: {raw!r}"
            )

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        masked = (self.zcode_api_key[:3] + "***") if self.zcode_api_key else "***"
        return (
            f"Settings(app={self.app_name!r}, env={self.environment!r}, "
            f"model={self.ai_model!r}, key={masked!r})"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance.

    Validation runs on first call.  Importing this from anywhere in the app
    guarantees the fail-fast contract: bad/missing config stops the process
    before it ever serves a request.
    """
    return Settings()


def reload_settings() -> Settings:
    """Force a re-read of the environment (useful in tests)."""
    get_settings.cache_clear()
    return get_settings()

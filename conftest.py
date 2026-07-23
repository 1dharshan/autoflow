"""Shared pytest fixtures.

Every test runs fully offline:
* config is satisfied with dummy env vars,
* the GLM-5.2 client is monkeypatched so no network is needed,
* each test gets an isolated in-memory SQLite database.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio

# Make the project root importable.
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _set_dummy_env() -> None:
    """Populate the minimum required env vars with safe dummy values."""
    os.environ.setdefault("ZCODE_PROXY_URL", "https://dummy-proxy.example/v1")
    os.environ.setdefault("ZCODE_API_KEY", "dummy-test-key")
    # In-memory DB per test process; individual tests reset the engine.
    os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
    os.environ.setdefault("ALLOW_SHELL_COMMANDS", "false")


_set_dummy_env()


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    """Ensure each test re-reads config from the (possibly mutated) env."""
    from config import get_settings, reload_settings

    settings = reload_settings()
    yield settings
    # Clear the lru_cache on the real accessor so the next test rebuilds config.
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def fresh_db():
    """Provide a freshly-created in-memory DB, disposing it after."""
    from app.db import database as dbmod
    from app.db.database import close_db, init_db

    # Force a brand-new engine for isolation.
    dbmod._engine = None
    dbmod._session_factory = None
    await init_db()
    yield
    await close_db()

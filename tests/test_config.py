"""Tests: secure token isolation & fail-fast configuration."""

from __future__ import annotations

import os

import pytest

from config import ConfigurationError, Settings, get_settings, reload_settings


def test_settings_load_from_env(monkeypatch):
    monkeypatch.setenv("ZCODE_PROXY_URL", "https://my.proxy/v1")
    monkeypatch.setenv("ZCODE_API_KEY", "sk-secret-123")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    s = Settings()
    assert s.zcode_proxy_url == "https://my.proxy/v1"
    assert s.zcode_api_key == "sk-secret-123"
    assert s.port == 8000
    assert s.ai_model == "glm-5.2"


def test_missing_required_credential_fails_fast(monkeypatch):
    # Remove BOTH required secrets.
    monkeypatch.delenv("ZCODE_PROXY_URL", raising=False)
    monkeypatch.delenv("ZCODE_API_KEY", raising=False)
    with pytest.raises(ConfigurationError) as exc_info:
        Settings()
    msg = str(exc_info.value)
    # Descriptive: must name the variable and hint at .env.example.
    assert "ZCODE_PROXY_URL" in msg
    assert ".env.example" in msg


def test_missing_api_key_only_fails_fast(monkeypatch):
    monkeypatch.setenv("ZCODE_PROXY_URL", "https://x/v1")
    monkeypatch.delenv("ZCODE_API_KEY", raising=False)
    with pytest.raises(ConfigurationError) as exc_info:
        Settings()
    assert "ZCODE_API_KEY" in str(exc_info.value)


def test_no_hardcoded_secrets_in_source():
    """Guard: config.py must not contain literal keys/URLs."""
    from pathlib import Path
    cfg = (Path(__file__).resolve().parent.parent / "config.py").read_text()
    # No real-looking API keys or specific proxy hosts committed.
    forbidden = ["sk-", "Bearer ", "api.openai.com", "z.ai"]
    for token in forbidden:
        assert token not in cfg, f"Hard-coded secret token found: {token!r}"


def test_defaults_are_sane(monkeypatch):
    monkeypatch.setenv("ZCODE_PROXY_URL", "https://x/v1")
    monkeypatch.setenv("ZCODE_API_KEY", "k")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    s = Settings()
    assert s.retry_max_attempts == 5
    assert s.allow_shell_commands is False  # shell OFF by default
    assert "rm -rf" in s.shell_blocked_patterns

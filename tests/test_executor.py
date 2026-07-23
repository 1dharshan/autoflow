"""Tests: the three modular action nodes (executor)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.schemas import ActionInstruction, RouterDecision
from app.services.executor import execute_action, execute_decision


# --------------------------------------------------------------------------- #
# Node 1: run_shell
# --------------------------------------------------------------------------- #
async def test_shell_disabled_by_default():
    action = ActionInstruction(type="run_shell", params={"command": "echo hi"})
    result = await execute_action(action)
    assert result.success is False
    assert "disabled" in (result.error or "").lower()


async def test_shell_blocked_pattern(monkeypatch):
    monkeypatch.setenv("ALLOW_SHELL_COMMANDS", "true")
    from config import reload_settings
    reload_settings()
    action = ActionInstruction(type="run_shell", params={"command": "rm -rf /tmp/x"})
    result = await execute_action(action)
    assert result.success is False
    assert "blocked" in (result.error or "").lower()


async def test_shell_executes_safe_command(monkeypatch):
    monkeypatch.setenv("ALLOW_SHELL_COMMANDS", "true")
    from config import reload_settings
    reload_settings()
    action = ActionInstruction(type="run_shell", params={"command": "echo hello-shell"})
    result = await execute_action(action)
    assert result.success is True
    assert "hello-shell" in str(result.output)


# --------------------------------------------------------------------------- #
# Node 2: http_post
# --------------------------------------------------------------------------- #
async def test_http_post_invalid_url():
    action = ActionInstruction(type="http_post", params={"url": "ftp://nope"})
    result = await execute_action(action)
    assert result.success is False
    assert "url" in (result.error or "").lower()


async def test_http_post_missing_url():
    action = ActionInstruction(type="http_post", params={})
    result = await execute_action(action)
    assert result.success is False


async def test_http_post_success_to_test_server(monkeypatch):
    """Use httpx's MockTransport to simulate a 200 response."""
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"received": True})

    transport = httpx.MockTransport(handler)

    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr("app.services.executor.httpx.AsyncClient", patched_client)

    action = ActionInstruction(
        type="http_post",
        params={"url": "https://example.com/hook", "body": {"event": "test"}},
    )
    result = await execute_action(action)
    assert result.success is True
    assert result.output["status_code"] == 200


# --------------------------------------------------------------------------- #
# Node 3: append_ledger
# --------------------------------------------------------------------------- #
async def test_append_ledger_jsonl(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger.jsonl"
    action = ActionInstruction(
        type="append_ledger",
        params={"file": str(ledger), "data": {"event": "deploy", "ok": True}},
    )
    result = await execute_action(action)
    assert result.success is True
    lines = ledger.read_text().strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["event"] == "deploy"


async def test_append_ledger_csv(tmp_path):
    ledger = tmp_path / "ledger.csv"
    action = ActionInstruction(
        type="append_ledger",
        params={"file": str(ledger), "data": {"a": 1, "b": 2}},
    )
    result = await execute_action(action)
    assert result.success is True
    text = ledger.read_text()
    assert "a,b" in text  # header written
    assert "1,2" in text


async def test_append_ledger_missing_data():
    action = ActionInstruction(type="append_ledger", params={"file": "x.jsonl"})
    result = await execute_action(action)
    assert result.success is False


# --------------------------------------------------------------------------- #
# Dispatch / decision runner
# --------------------------------------------------------------------------- #
async def test_unknown_action_type():
    # bypass schema validation to feed an unknown type
    action = ActionInstruction(type="run_shell", params={})  # build then override
    object.__setattr__(action, "type", "teleport")
    result = await execute_action(action)
    assert result.success is False
    assert "unknown" in (result.error or "").lower()


async def test_execute_decision_runs_all(tmp_path):
    decision = RouterDecision(
        intent="test",
        confidence=0.9,
        actions=[
            ActionInstruction(
                type="append_ledger",
                params={"file": str(tmp_path / "l.jsonl"), "data": {"x": 1}},
            ),
            ActionInstruction(type="append_ledger", params={"data": {"y": 2}}),
        ],
    )
    results = await execute_decision(decision)
    assert len(results) == 2
    assert all(r.success for r in results)

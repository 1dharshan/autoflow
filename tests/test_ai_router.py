"""Tests: GLM-5.2 router — prompt rigour, JSON parsing, retry behaviour.

The real OpenAI client is monkeypatched so these tests run fully offline and
deterministically.
"""

from __future__ import annotations

import json

import pytest

from app.services import ai_router
from app.schemas import RouterDecision


def test_system_prompt_forbids_prose():
    """The rigorous prompt must explicitly ban conversational wrappers."""
    p = ai_router.SYSTEM_PROMPT
    upper = p.upper()
    assert "JSON" in upper
    # must forbid markdown fences and prose wrappers
    assert "NO PROSE" in upper or "NEVER" in upper
    assert "fence" in p.lower() or "backtick" in p.lower()
    # must list all three action types
    for action in ("run_shell", "http_post", "append_ledger"):
        assert action in p


def test_strip_fences_removes_markdown_wrapper():
    raw = "```json\n{\"intent\": \"x\"}\n```"
    assert ai_router._strip_fences(raw) == '{"intent": "x"}'


def test_parse_decision_valid_json():
    decision = ai_router._parse_decision(
        json.dumps(
            {
                "intent": "deploy",
                "confidence": 0.8,
                "summary": "deploy the service",
                "actions": [
                    {"type": "http_post", "params": {"url": "https://x", "body": {}}}
                ],
            }
        )
    )
    assert isinstance(decision, RouterDecision)
    assert decision.intent == "deploy"
    assert len(decision.actions) == 1


def test_parse_decision_rejects_prose():
    """If the model emits chat text instead of JSON, parsing must raise."""
    with pytest.raises(ValueError):
        ai_router._parse_decision("Sure! Here is your plan: deploy everything.")


async def test_route_payload_uses_monkeypatched_client(monkeypatch):
    """route_payload should call the model and validate the response."""
    captured = {}

    class FakeChoice:
        class message:
            content = json.dumps(
                {
                    "intent": "notify",
                    "confidence": 0.9,
                    "summary": "notify team",
                    "actions": [],
                }
            )

    class FakeResp:
        choices = [FakeChoice()]

    class FakeCompletions:
        async def create(self, **kwargs):
            captured["messages"] = kwargs.get("messages")
            captured["model"] = kwargs.get("model")
            captured["response_format"] = kwargs.get("response_format")
            return FakeResp()

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(ai_router, "get_client", lambda: FakeClient())

    decision = await ai_router.route_payload({"text": "notify the team"})
    assert decision.intent == "notify"

    # Verify the call was structured correctly
    sys_msg = captured["messages"][0]["content"]
    assert sys_msg == ai_router.SYSTEM_PROMPT
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["model"] == "glm-5.2"

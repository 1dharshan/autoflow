"""Tests for prompt-to-workflow generation."""

from __future__ import annotations

from httpx import ASGITransport, AsyncClient

from app.services.workflow_generator import generate_workflow_graph


async def test_generator_creates_branching_slack_graph():
    graph = await generate_workflow_graph(
        "When a critical error arrives, send it to Slack and save a log"
    )

    assert graph["name"].startswith("when-a-critical")
    assert "gate" in graph["nodes"]
    assert graph["nodes"]["gate"]["type"] == "if"
    assert "slack" in graph["nodes"]
    assert "ledger" in graph["nodes"]
    assert any(conn.get("branch") == "true" for conn in graph["connections"])


async def test_generate_workflow_endpoint(fresh_db):
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/workflows/generate",
            json={"prompt": "Send Telegram alert for critical failures"},
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["source"] == "heuristic"
    assert "telegram" in data["nodes"]
    assert data["nodes"]["telegram"]["type"] == "telegram"

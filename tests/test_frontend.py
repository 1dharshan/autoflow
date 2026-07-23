"""Integration tests for the frontend UI endpoints and configuration queries.

Verifies:
  * GET / serves index.html dashboard (Accept: text/html),
  * GET /api/v1/settings returns masked system config settings,
  * POST /api/v1/transactions/clear truncates log rows.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db.database import get_session_factory
from app.db.models import TransactionLog


async def test_root_route_serves_html_dashboard(fresh_db):
    """Verify that root route serves the dashboard index.html on text/html accept header."""
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Browser request with Accept header
        resp = await client.get("/", headers={"Accept": "text/html,application/xhtml+xml"})
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
        assert "AI Automation Platform Dashboard" in resp.text
        assert "AutoFlow" in resp.text
        assert "Generate From Prompt" in resp.text
        assert "Templates" in resp.text

        # API/Standard request without Accept header serves JSON fallback
        resp_json = await client.get("/")
        assert resp_json.status_code == 200
        assert "application/json" in resp_json.headers.get("content-type", "")
        data = resp_json.json()
        assert "webhook" in data
        assert data["status"] == "ok"


def test_frontend_assets_include_execution_timeline():
    """Verify drawer debugging UI is present in the static JS/CSS assets."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    app_js = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
    style = (root / "app" / "static" / "style.css").read_text(encoding="utf-8")

    assert "Execution Timeline" in app_js
    assert "executionTimeline" in app_js
    assert ".execution-step" in style


async def test_settings_endpoint_returns_masked_config(fresh_db):
    """Verify settings properties return correct metadata without leakage."""
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/settings")
        assert resp.status_code == 200
        data = resp.json()
        assert "ai_model" in data
        assert data["ai_model"] == "glm-5.2"
        assert "allow_shell_commands" in data
        assert data["allow_shell_commands"] is False
        assert "database_url" in data
        assert "sqlite+aiosqlite" in data["database_url"]


async def test_clear_transactions_endpoint(fresh_db):
    """Verify that clear endpoint empties all ledger entries."""
    # Write a test row manually
    factory = get_session_factory()
    async with factory() as session:
        log = TransactionLog(
            workflow_name="temp-test-workflow",
            status="Success",
            raw_payload={"sample": "data"},
            http_status=202,
        )
        session.add(log)
        await session.commit()

        # Verify it is in database
        result = await session.execute(select(TransactionLog))
        rows = result.scalars().all()
        assert len(rows) == 1

    # Perform the clearing request
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/v1/transactions/clear")
        assert resp.status_code == 200
        assert "cleared successfully" in resp.json()["message"]

    # Verify database is now empty
    async with factory() as session:
        result = await session.execute(select(TransactionLog))
        rows = result.scalars().all()
        assert len(rows) == 0

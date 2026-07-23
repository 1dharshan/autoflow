"""End-to-end integration tests: webhook → background task → DB logging.

These prove the core spec requirements together:
  * POST /api/v1/webhook/{name} returns HTTP 202 immediately,
  * the background runner invokes the GLM-5.2 router then the executor,
  * the transaction is logged in SQLite with status Success/Failed,
  * raw payload + structured AI output are both persisted.
"""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.db.database import get_session_factory
from app.db.models import TransactionLog
from app.schemas import ActionInstruction, RouterDecision


@pytest.fixture
def patched_router(monkeypatch):
    """Replace GLM-5.2 with a deterministic stub decision."""
    async def fake_route(payload):
        return RouterDecision(
            intent="echo",
            confidence=1.0,
            summary="echo event",
            actions=[
                ActionInstruction(
                    type="append_ledger", params={"data": {"echoed": True}}
                )
            ],
        )
    monkeypatch.setattr("app.services.orchestrator.route_payload", fake_route)


async def test_webhook_returns_202_and_logs_transaction(fresh_db, patched_router):
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/webhook/deploy-event",
            json={"repo": "acme/api", "commit": "abc123"},
        )

    # Immediate acknowledgement
    assert resp.status_code == 202
    body = resp.json()
    assert body["accepted"] is True
    assert body["status"] == "queued"
    assert body["workflow"] == "deploy-event"

    # The background task runs after the response — give it a moment.
    import asyncio
    await asyncio.sleep(0.3)

    # The transaction must be logged with both raw payload and AI output.
    factory = get_session_factory()
    async with factory() as session:
        result = await session.execute(
            select(TransactionLog).where(TransactionLog.workflow_name == "deploy-event")
        )
        row = result.scalar_one()

    assert row.status == "Success"
    assert row.raw_payload["commit"] == "abc123"
    assert row.ai_output is not None
    assert row.ai_output["intent"] == "echo"
    assert row.processing_ms is not None and row.processing_ms >= 0


async def test_webhook_accepts_unstructured_payload(fresh_db, patched_router):
    """Spec: handle unstructured incoming payloads from various apps."""
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # A free-form payload with no schema
        resp = await client.post(
            "/api/v1/webhook/shopify-order",
            json={
                "random_app_field": True,
                "nested": {"deep": [1, 2, 3]},
                "notes": "unstructured webhook body",
            },
        )
    assert resp.status_code == 202

    import asyncio
    await asyncio.sleep(0.3)

    factory = get_session_factory()
    async with factory() as session:
        row = (
            await session.execute(
                select(TransactionLog).where(
                    TransactionLog.workflow_name == "shopify-order"
                )
            )
        ).scalar_one()
    assert row.raw_payload["nested"]["deep"] == [1, 2, 3]
    assert row.status == "Success"


async def test_failed_workflow_is_logged_as_failed(fresh_db, monkeypatch):
    """If GLM-5.2 raises, the row must be finalised as Failed, not hang."""

    async def boom(payload):
        raise RuntimeError("GLM-5.2 unavailable")

    monkeypatch.setattr("app.services.orchestrator.route_payload", boom)

    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post("/api/v1/webhook/broken", json={"x": 1})
    assert resp.status_code == 202  # still acked immediately

    import asyncio
    await asyncio.sleep(0.3)

    factory = get_session_factory()
    async with factory() as session:
        row = (
            await session.execute(
                select(TransactionLog).where(
                    TransactionLog.workflow_name == "broken"
                )
            )
        ).scalar_one()
    assert row.status == "Failed"
    assert row.error_message is not None
    assert "GLM-5.2 unavailable" in row.error_message


async def test_transactions_list_endpoint(fresh_db, patched_router):
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        await client.post("/api/v1/webhook/list-test", json={"a": 1})
        import asyncio
        await asyncio.sleep(0.3)
        resp = await client.get("/api/v1/transactions")

    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(t["workflow_name"] == "list-test" for t in data)


async def test_health_endpoints(fresh_db):
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/health")).status_code == 200
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"

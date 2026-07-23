"""Workflow orchestrator — the background task runner.

This is the engine that the webhook endpoint hands work off to.  It runs fully
asynchronously *after* the HTTP 202 has been returned to the client, so heavy
GLM-5.2 inference never blocks the caller.

Pipeline (every step is wrapped in retry/backoff where it touches the network):

    1. persist an initial "queued" TransactionLog row
    2. GLM-5.2 routes the raw payload  ->  RouterDecision   (retry/backoff)
    3. executor runs each action node   ->  [ActionResult]   (retry/backoff)
    4. update the row with status Success/Failed + AI output + action results

A top-level try/except guarantees the row is *always* finalised, so the
transaction log is a faithful ledger even when something blows up.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.core.logging_setup import get_logger
from app.db.database import get_session_factory
from app.db.models import TransactionLog
from app.schemas import RouterDecision
from app.services.ai_router import route_payload
from app.services.executor import execute_decision

logger = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _create_row(workflow: str, payload: dict[str, Any]) -> int:
    """Insert the initial transaction row and return its id."""
    factory = get_session_factory()
    async with factory() as session:
        row = TransactionLog(
            workflow_name=workflow,
            status="Failed",  # pessimistic default; flipped to Success on win
            raw_payload=payload,
            http_status=202,
            error_message="queued",
        )
        session.add(row)
        await session.commit()
        return row.id


async def _finalise_row(
    row_id: int,
    *,
    status: str,
    ai_output: dict[str, Any] | None,
    action_results: list[dict[str, Any]] | None,
    error_message: str | None,
    processing_ms: int,
) -> None:
    """Update the transaction row with the final outcome."""
    factory = get_session_factory()
    async with factory() as session:
        result = await session.execute(
            select(TransactionLog).where(TransactionLog.id == row_id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            logger.error("Transaction row %d vanished before finalise", row_id)
            return
        row.status = status
        row.ai_output = ai_output
        row.action_results = action_results
        row.error_message = error_message
        row.processing_ms = processing_ms
        await session.commit()


async def run_workflow(workflow: str, payload: dict[str, Any]) -> None:
    """End-to-end background processing of one webhook invocation.

    Designed to be invoked via ``BackgroundTasks.add_task``.  Never raises —
    every failure is captured in the transaction log.
    """
    t0 = time.perf_counter()
    row_id = await _create_row(workflow, payload)
    logger.info(
        "[%s] workflow started (row=%d, payload_keys=%s)",
        workflow, row_id, list(payload.keys()),
    )

    decision: RouterDecision | None = None
    action_results: list[dict[str, Any]] = []
    ai_output: dict[str, Any] | None = None
    error_message: str | None = None
    status = "Failed"

    try:
        # --- Step 1: GLM-5.2 routing (retry/backoff inside route_payload) ---
        decision = await route_payload(payload)
        ai_output = decision.model_dump()

        # --- Step 2: execute the decided action nodes -----------------------
        results = await execute_decision(decision)
        action_results = [r.model_dump() for r in results]

        all_ok = all(r.success for r in results)
        # If the router returned no actions, that is still a clean Success.
        status = "Success" if all_ok else "Failed"
        if not all_ok:
            failed = [r.type for r in results if not r.success]
            error_message = f"action(s) failed: {failed}"

    except Exception as exc:  # noqa: BLE001 - top-level safety net
        logger.exception("[%s] workflow crashed: %s", workflow, exc)
        error_message = f"{type(exc).__name__}: {exc}"
        status = "Failed"

    finally:
        processing_ms = int((time.perf_counter() - t0) * 1000)
        await _finalise_row(
            row_id,
            status=status,
            ai_output=ai_output,
            action_results=action_results or None,
            error_message=error_message,
            processing_ms=processing_ms,
        )
        logger.info(
            "[%s] workflow finished (row=%d, status=%s, %dms, actions=%d)",
            workflow, row_id, status, processing_ms, len(action_results),
        )


__all__ = ["run_workflow"]

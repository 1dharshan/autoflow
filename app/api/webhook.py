"""Webhook router.

Exposes ``POST /api/v1/webhook/{trigger_name}`` which accepts *any*
unstructured JSON payload from any external app, immediately returns **HTTP 202
Accepted**, and hands the work to the background task runner so the client
never waits on AI inference.

A separate GET endpoint lets you inspect past transactions.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Query,
    status,
)
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import TransactionLog
from app.schemas import TransactionOut, WebhookAck, SettingsOut
from app.services.orchestrator import run_workflow
from config import get_settings

router = APIRouter(prefix="/api/v1", tags=["webhook"])

DbSession = Annotated[AsyncSession, Depends(get_db)]


@router.post(
    "/webhook/{trigger_name}",
    response_model=WebhookAck,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Accept an unstructured webhook payload for async AI processing",
)
async def receive_webhook(
    background_tasks: BackgroundTasks,
    trigger_name: Annotated[
        str,
        Path(description="Name of the trigger / workflow.", min_length=1, max_length=255),
    ],
    payload: dict[str, Any] | list[Any] | str | None = None,
) -> WebhookAck:
    """Accept an incoming payload and queue it for background processing.

    Returns **202 Accepted** immediately.  The GLM-5.2 routing and action
    execution happen in the background so the caller never times out.
    """
    # Normalise: the DB stores a dict; wrap bare scalars/lists.
    if payload is None:
        body: dict[str, Any] = {}
    elif isinstance(payload, dict):
        body = payload
    else:
        body = {"value": payload}

    # Hand off to the orchestrator — returns immediately.
    background_tasks.add_task(run_workflow, trigger_name, body)

    return WebhookAck(
        accepted=True,
        status="queued",
        workflow=trigger_name,
        transaction_id=None,  # assigned inside the background task
        message=(
            f"Payload accepted for workflow '{trigger_name}'. "
            "It will be processed by GLM-5.2 in the background."
        ),
    )


@router.get(
    "/transactions",
    response_model=list[TransactionOut],
    summary="List recent transactions",
)
async def list_transactions(
    db: DbSession,
    workflow: Annotated[str | None, Query(description="Filter by workflow name.")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[TransactionOut]:
    """Return recent transaction log rows, newest first."""
    stmt = select(TransactionLog).order_by(TransactionLog.id.desc()).limit(limit)
    if workflow:
        stmt = stmt.where(TransactionLog.workflow_name == workflow)
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [TransactionOut.model_validate(r) for r in rows]


@router.get(
    "/transactions/{transaction_id}",
    response_model=TransactionOut,
    summary="Fetch a single transaction",
)
async def get_transaction(transaction_id: int, db: DbSession) -> TransactionOut:
    result = await db.execute(
        select(TransactionLog).where(TransactionLog.id == transaction_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Transaction not found.")
    return TransactionOut.model_validate(row)


@router.get(
    "/settings",
    response_model=SettingsOut,
    summary="Get configuration settings of the platform",
)
async def get_platform_settings() -> SettingsOut:
    """Return configuration details to display on the dashboard."""
    settings = get_settings()
    # Mask database credentials if they exist (only show type and database name)
    db_url = settings.database_url
    if "@" in db_url:
        # e.g. postgresql://user:pass@host:port/db -> postgresql://***@host:port/db
        prefix, rest = db_url.split("@", 1)
        scheme = prefix.split("://", 1)[0]
        db_url = f"{scheme}://***@{rest}"
    
    return SettingsOut(
        app_name=settings.app_name,
        environment=settings.environment,
        port=settings.port,
        host=settings.host,
        ai_model=settings.ai_model,
        allow_shell_commands=settings.allow_shell_commands,
        retry_max_attempts=settings.retry_max_attempts,
        database_url=db_url,
    )


@router.post(
    "/transactions/clear",
    summary="Clear all transactions from the log database",
)
async def clear_transactions(db: DbSession) -> dict[str, Any]:
    """Truncate the transaction_logs table."""
    await db.execute(delete(TransactionLog))
    await db.commit()
    return {"message": "All transaction logs cleared successfully."}

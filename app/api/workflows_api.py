"""Workflow & Credentials Vault endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.credentials import open_json, redact_json, seal_json
from app.db.database import get_db
from app.db.models import CredentialsVault, Workflow
from app.schemas.workflows import (
    CredentialsCreate,
    CredentialsOut,
    WorkflowCreate,
    WorkflowGenerateOut,
    WorkflowGenerateRequest,
    WorkflowOut,
    WorkflowTemplateOut,
    WorkflowUpdate,
)
from app.services.workflow_templates import get_template, list_templates
from app.services.workflow_generator import generate_workflow_graph
from app.services.workflow_engine import run_saved_workflow

router = APIRouter(prefix="/api/v1", tags=["workflows"])

DbSession = Annotated[AsyncSession, Depends(get_db)]


# Helper to redact sensitive credentials keys before returning to UI
def _redact_credentials(cred: CredentialsVault) -> CredentialsOut:
    try:
        masked = redact_json(open_json(cred.encrypted_data))
    except ValueError:
        masked = {"error": "Credential payload could not be opened."}

    return CredentialsOut(
        id=cred.id,
        name=cred.name,
        type=cred.type,
        encrypted_data=masked,
        created_at=cred.created_at,
    )


# --------------------------------------------------------------------------- #
# Workflows CRUD
# --------------------------------------------------------------------------- #
@router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(db: DbSession) -> list[WorkflowOut]:
    """Retrieve all custom workflows."""
    stmt = select(Workflow).order_by(Workflow.id.desc())
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [WorkflowOut.model_validate(r) for r in rows]


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(workflow_id: int, db: DbSession) -> WorkflowOut:
    """Fetch details of a single workflow."""
    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return WorkflowOut.model_validate(row)


@router.post("/workflows", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED)
async def create_workflow(payload: WorkflowCreate, db: DbSession) -> WorkflowOut:
    """Create a new custom visual workflow."""
    # Check for name collisions
    existing = await db.execute(select(Workflow).where(Workflow.name == payload.name))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=400,
            detail=f"Workflow name '{payload.name}' is already taken.",
        )

    row = Workflow(
        name=payload.name,
        nodes=payload.nodes,
        connections=payload.connections,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return WorkflowOut.model_validate(row)


@router.put("/workflows/{workflow_id}", response_model=WorkflowOut)
async def update_workflow(
    workflow_id: int, payload: WorkflowUpdate, db: DbSession
) -> WorkflowOut:
    """Update nodes or name of an existing visual workflow."""
    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")

    if payload.name is not None:
        # Prevent collisions
        collision = await db.execute(
            select(Workflow).where(Workflow.name == payload.name, Workflow.id != workflow_id)
        )
        if collision.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=400,
                detail=f"Workflow name '{payload.name}' is already taken.",
            )
        row.name = payload.name

    if payload.nodes is not None:
        row.nodes = payload.nodes
    if payload.connections is not None:
        row.connections = payload.connections

    await db.commit()
    await db.refresh(row)
    return WorkflowOut.model_validate(row)


@router.delete("/workflows/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(workflow_id: int, db: DbSession) -> None:
    """Delete a custom workflow by ID."""
    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    await db.delete(row)
    await db.commit()


@router.post("/workflows/{workflow_id}/run")
async def run_workflow_now(
    workflow_id: int, payload: dict[str, Any] | None, db: DbSession
) -> dict[str, Any]:
    """Run a saved visual workflow with an optional manual payload."""
    result = await db.execute(select(Workflow).where(Workflow.id == workflow_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    return await run_saved_workflow(row, payload or {})


@router.post("/workflows/generate", response_model=WorkflowGenerateOut)
async def generate_workflow(payload: WorkflowGenerateRequest) -> WorkflowGenerateOut:
    """Generate a visual workflow graph from a natural-language prompt."""
    graph = await generate_workflow_graph(payload.prompt)
    return WorkflowGenerateOut(**graph)


@router.get("/workflow-templates", response_model=list[WorkflowTemplateOut])
async def workflow_templates() -> list[WorkflowTemplateOut]:
    """Return built-in starter templates for the visual builder."""
    return [WorkflowTemplateOut(**template) for template in list_templates()]


@router.get("/workflow-templates/{template_id}", response_model=WorkflowTemplateOut)
async def workflow_template(template_id: str) -> WorkflowTemplateOut:
    """Return one built-in workflow template by id."""
    template = get_template(template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Workflow template not found.")
    return WorkflowTemplateOut(**template)


# --------------------------------------------------------------------------- #
# Credentials CRUD
# --------------------------------------------------------------------------- #
@router.get("/credentials", response_model=list[CredentialsOut])
async def list_credentials(db: DbSession) -> list[CredentialsOut]:
    """Retrieve all credentials stored in vault, with sensitive keys masked."""
    stmt = select(CredentialsVault).order_by(CredentialsVault.id.desc())
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [_redact_credentials(r) for r in rows]


@router.post("/credentials", response_model=CredentialsOut, status_code=status.HTTP_201_CREATED)
async def create_credential(payload: CredentialsCreate, db: DbSession) -> CredentialsOut:
    """Add new API keys/OAuth credentials to the database."""
    # Check for name collisions
    existing = await db.execute(
        select(CredentialsVault).where(CredentialsVault.name == payload.name)
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=400,
            detail=f"Credentials with name '{payload.name}' already exist.",
        )

    row = CredentialsVault(
        name=payload.name,
        type=payload.type,
        encrypted_data=seal_json(payload.encrypted_data),
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _redact_credentials(row)


@router.delete("/credentials/{credential_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_credential(credential_id: int, db: DbSession) -> None:
    """Remove credentials from vault by ID."""
    result = await db.execute(
        select(CredentialsVault).where(CredentialsVault.id == credential_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Credentials not found.")
    await db.delete(row)
    await db.commit()

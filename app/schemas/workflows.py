"""Pydantic schemas for Workflows and Credentials Vault."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class WorkflowCreate(BaseModel):
    """Payload to create a visual workflow."""

    name: str = Field(..., min_length=1, max_length=255)
    nodes: dict[str, Any] = Field(default_factory=dict)
    connections: list[Any] = Field(default_factory=list)


class WorkflowUpdate(BaseModel):
    """Payload to update an existing visual workflow."""

    name: str | None = Field(None, min_length=1, max_length=255)
    nodes: dict[str, Any] | None = None
    connections: list[Any] | None = None


class WorkflowOut(BaseModel):
    """Output details representing a visual workflow."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    nodes: dict[str, Any]
    connections: list[Any]
    created_at: datetime


class WorkflowGenerateRequest(BaseModel):
    """Natural-language request to generate a workflow graph."""

    prompt: str = Field(..., min_length=3, max_length=4000)


class WorkflowGenerateOut(BaseModel):
    """Generated workflow graph returned to the visual builder."""

    name: str
    nodes: dict[str, Any]
    connections: list[Any]
    summary: str
    source: str = "heuristic"


class WorkflowTemplateOut(BaseModel):
    """Built-in workflow template shown in the gallery."""

    id: str
    name: str
    category: str
    description: str
    nodes: dict[str, Any]
    connections: list[Any]


class CredentialsCreate(BaseModel):
    """Payload to store credentials."""

    name: str = Field(..., min_length=1, max_length=255)
    type: str = Field(..., min_length=1, max_length=64)  # e.g., 'telegram', 'slack', 'google_sheets'
    encrypted_data: dict[str, Any] = Field(..., description="Key-value config parameters (e.g. token, webhook_url)")


class CredentialsOut(BaseModel):
    """Output details representing credentials (redacted for security)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    type: str
    encrypted_data: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

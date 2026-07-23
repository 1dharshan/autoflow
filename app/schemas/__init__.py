"""Pydantic schemas for API contracts and AI-output validation.

These models are the *single source of truth* for the shape of:

* the webhook acknowledgement (HTTP 202)        -> ``WebhookAck``
* one action the AI decided to run              -> ``ActionInstruction``
* the full structured decision from GLM-5.2     -> ``RouterDecision``
* one action's outcome after the executor runs  -> ``ActionResult``
* the transaction row as exposed by the API     -> ``TransactionOut``
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ActionType = Literal[
    "run_shell",
    "http_post",
    "append_ledger",
    "telegram",
    "slack",
    "google_sheets",
    "set",
    "if",
]

# Status literals — exactly the words the spec asks the DB to store.
StatusLiteral = Literal["Success", "Failed"]


# --------------------------------------------------------------------------- #
# Webhook layer
# --------------------------------------------------------------------------- #
class WebhookAck(BaseModel):
    """Immediate HTTP 202 response so the client never times out."""

    accepted: bool = True
    status: str = "queued"
    workflow: str
    transaction_id: int | None = None
    message: str = (
        "Payload accepted and queued for AI processing in the background."
    )


# --------------------------------------------------------------------------- #
# AI router decision schema
# --------------------------------------------------------------------------- #
class ActionInstruction(BaseModel):
    """A single key-value action step produced by GLM-5.2."""

    type: ActionType = Field(
        ...,
        description=(
            "run_shell | http_post | append_ledger | telegram | slack | google_sheets"
            " | set | if"
        ),
    )
    # Free-form key/value bag so each action type carries what it needs:
    #   run_shell:     {"command": "..."} or {"script": "..."}
    #   http_post:     {"url": "...", "headers": {...}, "body": {...}}
    #   append_ledger: {"file": "ledger.jsonl", "data": {...}}
    params: dict[str, Any] = Field(default_factory=dict)
    name: str | None = Field(None, description="Optional human label.")


class RouterDecision(BaseModel):
    """The fully-validated structured output expected from GLM-5.2.

    The AI is *required* to emit JSON matching this shape — no prose, no
    markdown fences, no conversational wrapper.
    """

    intent: str = Field(..., description="Detected intent, e.g. 'deploy', 'notify'.")
    confidence: float = Field(..., ge=0.0, le=1.0)
    summary: str = Field("", description="One-line plain summary of the payload.")
    actions: list[ActionInstruction] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Executor result schema
# --------------------------------------------------------------------------- #
class ActionResult(BaseModel):
    """Outcome of running one action node."""

    type: ActionType
    success: bool
    output: Any = None
    error: str | None = None
    duration_ms: int = 0


# --------------------------------------------------------------------------- #
# API output
# --------------------------------------------------------------------------- #
class TransactionOut(BaseModel):
    """Public projection of a TransactionLog row."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_name: str
    trigger_timestamp: datetime
    status: StatusLiteral
    raw_payload: dict[str, Any]
    ai_output: dict[str, Any] | None = None
    action_results: list[Any] | None = None
    error_message: str | None = None
    processing_ms: int | None = None


# --------------------------------------------------------------------------- #
# Settings output
# --------------------------------------------------------------------------- #
class SettingsOut(BaseModel):
    """Configuration settings exposed to the frontend."""

    app_name: str
    environment: str
    port: int
    host: str
    ai_model: str
    allow_shell_commands: bool
    retry_max_attempts: int
    database_url: str

"""ORM models.

A single ``TransactionLog`` table records every webhook invocation end-to-end:

* workflow name        — the ``trigger_name`` from the URL path
* trigger timestamp    — when the webhook fired (UTC, ISO-8601)
* execution status     — ``Success`` / ``Failed``  (spec literal)
* raw incoming payload — the unstructured body exactly as received
* structured AI output — the validated JSON decision produced by GLM-5.2

Extra diagnostic columns (action results, error message, processing time) are
included to make the platform useful in production without altering the spec.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def _utcnow() -> datetime:
    """Timezone-aware UTC 'now' (SQLAlchemy default callable)."""
    return datetime.now(timezone.utc)


class TransactionLog(Base):
    """One row per webhook → AI → executor pipeline run."""

    __tablename__ = "transaction_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # --- spec-required fields ------------------------------------------- #
    workflow_name: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    trigger_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    raw_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    ai_output: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # --- diagnostics ---------------------------------------------------- #
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action_results: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    processing_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<TransactionLog id={self.id} workflow={self.workflow_name!r} "
            f"status={self.status!r}>"
        )


class Workflow(Base):
    """Stores visual workflow graphs created by users on the canvas."""

    __tablename__ = "workflows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    nodes: Mapped[dict] = mapped_column(JSON, nullable=False)  # holds node configurations
    connections: Mapped[list] = mapped_column(JSON, nullable=False)  # connections between nodes
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Workflow id={self.id} name={self.name!r}>"


class CredentialsVault(Base):
    """Stores credentials (API keys, bot tokens, OAuth) used by integration nodes."""

    __tablename__ = "credentials_vault"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_data: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<CredentialsVault id={self.id} name={self.name!r} type={self.type!r}>"


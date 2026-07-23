"""Health & readiness endpoints."""

import os
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from app import __version__
from config import get_settings

router = APIRouter(tags=["health"])


@router.get("/")
def root(request: Request) -> Any:
    """Root informational endpoint or web UI dashboard."""
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        static_index = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "static",
            "index.html",
        )
        if os.path.exists(static_index):
            return FileResponse(static_index)

    settings = get_settings()
    return {
        "name": settings.app_name,
        "version": __version__,
        "status": "ok",
        "docs": "/docs",
        "webhook": "/api/v1/webhook/{trigger_name}",
    }


@router.get("/health")
def health() -> dict:
    """Liveness probe."""
    return {"status": "healthy", "version": __version__}


@router.get("/health/ready")
async def readiness() -> dict:
    """Readiness probe — verifies the DB pool is usable."""
    from app.db.database import get_engine
    from sqlalchemy import text

    engine = get_engine()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready", "database": "ok"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "not_ready", "database": str(exc)}

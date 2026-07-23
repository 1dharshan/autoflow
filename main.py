"""FastAPI application entry point.

Run locally with::

    uvicorn main:app --reload --port 8000

The app uses an async lifespan to:
  * validate configuration (fail-fast on missing credentials),
  * initialise the SQLite database,
  * assemble the API routers,
  * dispose the DB pool on shutdown.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import health as health_router
from app.api import webhook as webhook_router
from app.api import workflows_api as workflows_router
from app.core.logging_setup import configure_logging, get_logger
from app.db.database import close_db, init_db
from config import ConfigurationError, get_settings

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application startup/shutdown lifecycle.

    Startup validates config (raises on missing secrets — fail fast) and
    creates the DB schema.  Shutdown disposes the DB pool.
    """
    configure_logging()
    try:
        settings = get_settings()
    except ConfigurationError as exc:
        # Print a clear, actionable message before the process dies.
        logger.error("Configuration error — refusing to start:\n%s", exc)
        raise

    logger.info(
        "Starting %s v%s (env=%s, model=%s)",
        settings.app_name, __version__, settings.environment, settings.ai_model,
    )

    await init_db()
    logger.info("Database ready — serving requests")

    yield

    logger.info("Shutting down — disposing DB pool")
    await close_db()


def create_app() -> FastAPI:
    """Application factory."""
    settings = get_settings()
    app = FastAPI(
        title="AI Automation Platform",
        description=(
            "A local-first, self-hosted n8n alternative. "
            "Webhooks are routed by GLM-5.2 into structured, executable "
            "automation actions — all running locally with zero per-run cost."
        ),
        version=__version__,
        lifespan=lifespan,
    )

    app.include_router(health_router.router)
    app.include_router(webhook_router.router)
    app.include_router(workflows_router.router)

    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "static")
    os.makedirs(static_dir, exist_ok=True)
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    return app


# Build eagerly so `uvicorn main:app` finds a ready instance.
app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.environment == "development",
    )

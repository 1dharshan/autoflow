"""AI Automation Platform — a local-first, self-hosted n8n alternative.

The package is organised as:

* ``app.core``    - cross-cutting concerns (logging, retry/backoff resilience)
* ``app.db``      - async SQLAlchemy engine, session factory and ORM models
* ``app.schemas`` - Pydantic request/response/action models
* ``app.services``- the AI brain (GLM-5.2 router), the action executor and the
                    background-task orchestrator that ties them together
* ``app.api``     - FastAPI routers (health + webhook)
* ``app.main``    - FastAPI application assembly + lifespan
"""

__version__ = "1.0.0"

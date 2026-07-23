# AI Automation Platform

A local-first, self-hosted automation platform inspired by n8n. It combines a
FastAPI backend, a lightweight workflow dashboard, SQLite persistence, and a
GLM-5.2 routing brain that can turn unstructured webhook payloads into
structured automation actions.

## What It Does

- Accepts any JSON webhook at `/api/v1/webhook/{trigger_name}`.
- Returns `202 Accepted` immediately so callers do not wait for AI inference.
- Sends the payload to GLM-5.2 through an OpenAI-compatible ZCode endpoint.
- Validates the AI response as structured action JSON.
- Executes supported nodes:
  - `run_shell`
  - `http_post`
  - `append_ledger`
  - `telegram`
  - `slack`
  - `google_sheets`
  - `set`
  - `if`
- Logs every run to SQLite with raw payload, action results, status, and timing.
- Stores visual workflow graphs through `/api/v1/workflows`.
- Runs saved workflows through `/api/v1/workflows/{workflow_id}/run`.
- Provides a browser dashboard at `/` for logs, webhook testing, and a starter visual workflow builder.

## Current Architecture

```text
External app
  -> FastAPI webhook
  -> Background runner
  -> GLM-5.2 router
  -> Action executor
  -> SQLite transaction log
```

Important files:

- `main.py` - FastAPI application factory and static dashboard mount.
- `config.py` - environment-only configuration and fail-fast validation.
- `app/api/webhook.py` - webhook, transaction, settings, and clear-log APIs.
- `app/api/workflows_api.py` - workflow and credential APIs.
- `app/services/ai_router.py` - GLM-5.2 structured router.
- `app/services/executor.py` - action node executor.
- `app/services/workflow_engine.py` - saved workflow graph execution.
- `app/core/credentials.py` - local credential sealing and redaction helpers.
- `app/static/` - dashboard UI.

## Visual Builder

The Workflows tab now includes a lightweight node canvas:

- Describe an automation in plain English and generate a starter graph.
- Load built-in templates for common automations.
- Click node types from the palette to add them.
- Drag nodes to arrange the flow.
- Select a node to edit its label and JSON parameters.
- Connect nodes manually from the workflow details panel.
- Use `true` and `false` branch labels for `if` node routes.
- Save the generated graph to the backend.
- Run saved workflows and see the run appear in the transaction ledger.
- Branch workflows with a basic `if` node and enrich payloads with a `set` node.
- Inspect workflow runs with a node-by-node execution timeline in the drawer.

Example prompt:

```text
When a critical error arrives, send it to Slack and save it to the ledger.
```

Built-in templates include:

- Critical Alert to Slack
- Telegram Error Digest
- Webhook to Google Sheets
- HTTP API Call with Audit

This is intentionally dependency-light for the first builder milestone. A later
version can replace it with a richer canvas library once the workflow data model
is stable.

## Setup

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill in at least:

```ini
ZCODE_PROXY_URL=https://your-zcode-proxy-endpoint/v1
ZCODE_API_KEY=your-private-api-key
```

Optional but recommended for credential vault sealing:

```ini
CREDENTIALS_SECRET=generate-a-long-random-local-secret
```

Run the server:

```bash
uvicorn main:app --reload --port 8000
```

Open:

- Dashboard: `http://localhost:8000/`
- API docs: `http://localhost:8000/docs`

## Example Webhook

```bash
curl -X POST http://localhost:8000/api/v1/webhook/deploy-event ^
  -H "Content-Type: application/json" ^
  -d "{\"repo\":\"acme/api\",\"commit\":\"abc123\",\"event\":\"push\"}"
```

## n8n-Style Roadmap

The project now has the backend foundation for a visual automation product.
The next best improvements are:

1. Add visible drag handles on nodes for faster canvas connections.
2. Add per-node test runs and replay-from-failed-node.
3. Add approval gates for risky AI-proposed actions.
4. Move background execution to a durable queue for production use.
5. Add import/export for custom workflow templates.
6. Add real credential pickers inside node config panels.
7. Upgrade the prompt generator from heuristic templates to model-backed graph planning.

## Tests

```bash
python -m pytest
```

The test suite is designed to run offline with dummy environment values and an
in-memory SQLite database.

## Security Notes

- Shell execution is disabled by default.
- Destructive shell patterns are blocked even when shell execution is enabled.
- Credentials returned to the UI are redacted.
- New credentials are sealed before being stored in SQLite.
- For production teams, use a dedicated secrets manager or a stronger KMS-backed
  encryption layer.

## License

MIT

"""Built-in workflow templates.

Templates are deliberately plain dictionaries using the same graph format as
the canvas and workflow API. That keeps templates importable, editable, and
ready for execution without a conversion layer.
"""

from __future__ import annotations

from typing import Any


def _node(name: str, node_type: str, params: dict[str, Any], x: int, y: int) -> dict[str, Any]:
    return {
        "name": name,
        "type": node_type,
        "params": params,
        "position": {"x": x, "y": y},
    }


TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "critical-alert-to-slack",
        "name": "Critical Alert to Slack",
        "category": "Incident Response",
        "description": "Route critical incoming alerts to Slack and save a local audit record.",
        "nodes": {
            "webhook": _node("Webhook Trigger", "webhook", {}, 60, 120),
            "gate": _node(
                "Only Critical",
                "if",
                {"path": "payload.severity", "operator": "eq", "value": "critical"},
                310,
                120,
            ),
            "slack": _node(
                "Send Slack Message",
                "slack",
                {"webhook_url": "replace-with-slack-webhook", "text": "Critical alert received"},
                570,
                70,
            ),
            "ledger": _node(
                "Append Audit Ledger",
                "append_ledger",
                {"file": "data/critical-alerts.jsonl", "data": {"event": "critical-alert"}},
                570,
                190,
            ),
        },
        "connections": [
            {"source": "webhook", "target": "gate"},
            {"source": "gate", "target": "slack", "branch": "true"},
            {"source": "gate", "target": "ledger", "branch": "true"},
        ],
    },
    {
        "id": "telegram-error-digest",
        "name": "Telegram Error Digest",
        "category": "Notifications",
        "description": "Send high-priority error payloads to Telegram and keep a local JSONL record.",
        "nodes": {
            "manual": _node("Manual Trigger", "manual_trigger", {}, 60, 110),
            "set": _node("Prepare Message", "set", {"fields": {"channel": "telegram", "priority": "high"}}, 300, 110),
            "telegram": _node(
                "Send Telegram Message",
                "telegram",
                {"bot_token": "replace-with-bot-token", "chat_id": "replace-with-chat-id", "text": "Error digest"},
                560,
                70,
            ),
            "ledger": _node(
                "Append Local Ledger",
                "append_ledger",
                {"file": "data/telegram-digest.jsonl", "data": {"sent": "telegram-digest"}},
                560,
                190,
            ),
        },
        "connections": [
            {"source": "manual", "target": "set"},
            {"source": "set", "target": "telegram"},
            {"source": "set", "target": "ledger"},
        ],
    },
    {
        "id": "webhook-to-google-sheets",
        "name": "Webhook to Google Sheets",
        "category": "Data Capture",
        "description": "Capture any webhook and append a row to Google Sheets.",
        "nodes": {
            "webhook": _node("Webhook Trigger", "webhook", {}, 60, 110),
            "sheets": _node(
                "Append Google Sheet",
                "google_sheets",
                {
                    "spreadsheet_id": "replace-with-sheet-id",
                    "range": "Sheet1!A1",
                    "access_token": "replace-with-access-token",
                    "values": [["Webhook received"]],
                },
                340,
                110,
            ),
        },
        "connections": [{"source": "webhook", "target": "sheets"}],
    },
    {
        "id": "api-call-with-audit",
        "name": "HTTP API Call with Audit",
        "category": "API Automation",
        "description": "Call an external API, then append an audit row locally.",
        "nodes": {
            "manual": _node("Manual Trigger", "manual_trigger", {}, 60, 110),
            "http": _node(
                "Call External API",
                "http_post",
                {"url": "https://example.com/webhook", "body": {"message": "hello"}},
                320,
                110,
            ),
            "ledger": _node(
                "Append Audit Ledger",
                "append_ledger",
                {"file": "data/api-audit.jsonl", "data": {"called": "external-api"}},
                590,
                110,
            ),
        },
        "connections": [
            {"source": "manual", "target": "http"},
            {"source": "http", "target": "ledger"},
        ],
    },
]


def list_templates() -> list[dict[str, Any]]:
    """Return all built-in workflow templates."""
    return TEMPLATES


def get_template(template_id: str) -> dict[str, Any] | None:
    """Return a template by id."""
    return next((template for template in TEMPLATES if template["id"] == template_id), None)

"""Generate workflow graphs from natural-language prompts.

This is the first AI-native builder layer. It returns the same graph shape the
visual canvas already edits and saves. A deterministic heuristic fallback keeps
the feature useful offline and makes the contract easy to test.
"""

from __future__ import annotations

import re
from typing import Any


def _slug(text: str) -> str:
    words = re.findall(r"[a-zA-Z0-9]+", text.lower())
    return "-".join(words[:4]) or "generated-workflow"


def _node(name: str, node_type: str, params: dict[str, Any], x: int, y: int) -> dict[str, Any]:
    return {
        "name": name,
        "type": node_type,
        "params": params,
        "position": {"x": x, "y": y},
    }


def _heuristic_graph(prompt: str) -> dict[str, Any]:
    text = prompt.lower()
    nodes: dict[str, Any] = {
        "manual": _node("Manual Trigger", "manual_trigger", {}, 60, 110),
    }
    connections: list[dict[str, str]] = []
    previous = "manual"
    x = 320

    if any(word in text for word in ["critical", "error", "alert", "failed", "failure"]):
        nodes["gate"] = _node(
            "Check Priority",
            "if",
            {"path": "payload.severity", "operator": "eq", "value": "critical"},
            x,
            110,
        )
        connections.append({"source": previous, "target": "gate"})
        previous = "gate"
        x += 260

    if "slack" in text:
        nodes["slack"] = _node(
            "Send Slack Message",
            "slack",
            {"webhook_url": "replace-with-slack-webhook", "text": "Automation alert"},
            x,
            70,
        )
        connections.append({"source": previous, "target": "slack", **({"branch": "true"} if previous == "gate" else {})})
        x += 260

    if "telegram" in text:
        nodes["telegram"] = _node(
            "Send Telegram Message",
            "telegram",
            {"bot_token": "replace-with-bot-token", "chat_id": "replace-with-chat-id", "text": "Automation alert"},
            x,
            180,
        )
        connections.append({"source": previous, "target": "telegram", **({"branch": "true"} if previous == "gate" else {})})
        x += 260

    if "sheet" in text or "spreadsheet" in text or "google" in text:
        nodes["sheets"] = _node(
            "Append Google Sheet",
            "google_sheets",
            {
                "spreadsheet_id": "replace-with-sheet-id",
                "range": "Sheet1!A1",
                "access_token": "replace-with-access-token",
                "values": [["Automation event"]],
            },
            x,
            290,
        )
        connections.append({"source": previous, "target": "sheets", **({"branch": "true"} if previous == "gate" else {})})
        x += 260

    if "http" in text or "webhook" in text or "api" in text:
        nodes["http"] = _node(
            "Call HTTP API",
            "http_post",
            {"url": "https://example.com/webhook", "body": {"message": "Automation event"}},
            x,
            110,
        )
        connections.append({"source": previous, "target": "http", **({"branch": "true"} if previous == "gate" else {})})
        x += 260

    if len(nodes) == 1:
        nodes["set"] = _node("Prepare Data", "set", {"fields": {"status": "new"}}, x, 70)
        nodes["ledger"] = _node(
            "Append Local Ledger",
            "append_ledger",
            {"file": "data/generated-workflow.jsonl", "data": {"message": "Generated workflow ran"}},
            x + 260,
            70,
        )
        connections.extend([
            {"source": "manual", "target": "set"},
            {"source": "set", "target": "ledger"},
        ])
    elif "ledger" in text or "log" in text or "save" in text:
        nodes["ledger"] = _node(
            "Append Local Ledger",
            "append_ledger",
            {"file": "data/generated-workflow.jsonl", "data": {"message": "Generated workflow ran"}},
            x,
            110,
        )
        connections.append({"source": previous, "target": "ledger", **({"branch": "true"} if previous == "gate" else {})})

    return {
        "name": _slug(prompt),
        "nodes": nodes,
        "connections": connections,
        "summary": "Generated a starter workflow from your prompt. Replace placeholder credentials before production use.",
        "source": "heuristic",
    }


async def generate_workflow_graph(prompt: str) -> dict[str, Any]:
    """Generate a workflow graph.

    The deterministic fallback is intentionally the default for now. It creates
    useful editable graphs without making tests or local demos depend on a live
    model call.
    """
    return _heuristic_graph(prompt)

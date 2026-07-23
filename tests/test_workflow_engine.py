"""Tests for saved visual workflow graph execution."""

from __future__ import annotations

import json

from app.db.models import Workflow
from app.services.workflow_engine import execute_workflow_graph


async def test_graph_engine_runs_set_if_and_connected_action(tmp_path):
    ledger = tmp_path / "critical.jsonl"
    workflow = Workflow(
        id=1,
        name="critical-alert",
        nodes={
            "manual": {"name": "Manual", "type": "manual_trigger", "params": {}},
            "enrich": {
                "name": "Add fields",
                "type": "set",
                "params": {"fields": {"team": "ops"}},
            },
            "gate": {
                "name": "Only critical",
                "type": "if",
                "params": {"path": "payload.severity", "operator": "eq", "value": "critical"},
            },
            "ledger": {
                "name": "Write critical",
                "type": "append_ledger",
                "params": {"file": str(ledger), "data": {"alert": "critical"}},
            },
        },
        connections=[
            {"source": "manual", "target": "enrich"},
            {"source": "enrich", "target": "gate"},
            {"source": "gate", "target": "ledger", "branch": "true"},
        ],
    )

    decision, reports, context = await execute_workflow_graph(
        workflow, {"severity": "critical"}
    )

    assert decision.intent == "saved workflow"
    assert [report["node_id"] for report in reports] == ["manual", "enrich", "gate", "ledger"]
    assert all(report["success"] for report in reports)
    assert context["team"] == "ops"
    assert ledger.exists()
    assert json.loads(ledger.read_text().strip()) == {"alert": "critical"}


async def test_graph_engine_skips_false_branch(tmp_path):
    ledger = tmp_path / "critical.jsonl"
    workflow = Workflow(
        id=2,
        name="non-critical-alert",
        nodes={
            "manual": {"name": "Manual", "type": "manual_trigger", "params": {}},
            "gate": {
                "name": "Only critical",
                "type": "if",
                "params": {"path": "payload.severity", "operator": "eq", "value": "critical"},
            },
            "ledger": {
                "name": "Write critical",
                "type": "append_ledger",
                "params": {"file": str(ledger), "data": {"alert": "critical"}},
            },
        },
        connections=[
            {"source": "manual", "target": "gate"},
            {"source": "gate", "target": "ledger", "branch": "true"},
        ],
    )

    _decision, reports, _context = await execute_workflow_graph(
        workflow, {"severity": "info"}
    )

    assert [report["node_id"] for report in reports] == ["manual", "gate"]
    assert not ledger.exists()


async def test_graph_engine_routes_false_branch(tmp_path):
    ledger = tmp_path / "non-critical.jsonl"
    workflow = Workflow(
        id=3,
        name="false-branch-alert",
        nodes={
            "manual": {"name": "Manual", "type": "manual_trigger", "params": {}},
            "gate": {
                "name": "Only critical",
                "type": "if",
                "params": {"path": "payload.severity", "operator": "eq", "value": "critical"},
            },
            "ledger": {
                "name": "Write non-critical",
                "type": "append_ledger",
                "params": {"file": str(ledger), "data": {"alert": "not-critical"}},
            },
        },
        connections=[
            {"source": "manual", "target": "gate"},
            {"source": "gate", "target": "ledger", "branch": "false"},
        ],
    )

    _decision, reports, _context = await execute_workflow_graph(
        workflow, {"severity": "info"}
    )

    assert [report["node_id"] for report in reports] == ["manual", "gate", "ledger"]
    assert ledger.exists()
    assert json.loads(ledger.read_text().strip()) == {"alert": "not-critical"}

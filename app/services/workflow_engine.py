"""Execute saved visual workflow graphs.

The UI stores workflows as flexible JSON (`nodes` + `connections`). This module
normalises common canvas shapes into the existing ActionInstruction format so
the visual builder and the AI router share one execution backend.
"""

from __future__ import annotations

import time
from typing import Any

from app.db.database import get_session_factory
from app.db.models import TransactionLog, Workflow
from app.schemas import ActionInstruction, ActionResult, RouterDecision
from app.services.executor import execute_action


def _node_id(node: dict[str, Any]) -> str:
    return str(node.get("id") or node.get("key") or node.get("name") or "")


def _node_type(node: dict[str, Any]) -> str:
    return str(node.get("type") or node.get("action") or node.get("node_type") or "").strip()


def _node_params(node: dict[str, Any]) -> dict[str, Any]:
    params = node.get("params") or node.get("parameters") or node.get("config") or {}
    return dict(params) if isinstance(params, dict) else {}


def _as_node_list(nodes: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    if isinstance(nodes, list):
        return [n for n in nodes if isinstance(n, dict)]
    if isinstance(nodes, dict):
        items = nodes.get("items")
        if isinstance(items, list):
            return [n for n in items if isinstance(n, dict)]
        out = []
        for key, value in nodes.items():
            if isinstance(value, dict):
                out.append({"id": key, **value})
        return out
    return []


def _connection_pair(connection: Any) -> tuple[str, str, str | None] | None:
    if isinstance(connection, dict):
        source = connection.get("source") or connection.get("from") or connection.get("source_id")
        target = connection.get("target") or connection.get("to") or connection.get("target_id")
        branch = connection.get("branch") or connection.get("condition") or connection.get("label")
        if isinstance(source, dict):
            source = source.get("id")
        if isinstance(target, dict):
            target = target.get("id")
        if source and target:
            return str(source), str(target), str(branch).lower() if branch else None
    if isinstance(connection, (list, tuple)) and len(connection) >= 2:
        branch = str(connection[2]).lower() if len(connection) >= 3 else None
        return str(connection[0]), str(connection[1]), branch
    return None


def _topological_order(nodes: list[dict[str, Any]], connections: list[Any]) -> list[dict[str, Any]]:
    by_id = {_node_id(node): node for node in nodes if _node_id(node)}
    if not by_id:
        return nodes

    edges: dict[str, list[str]] = {node_id: [] for node_id in by_id}
    indegree: dict[str, int] = {node_id: 0 for node_id in by_id}
    for connection in connections:
        pair = _connection_pair(connection)
        if pair is None:
            continue
        source, target, _branch = pair
        if source in by_id and target in by_id:
            edges[source].append(target)
            indegree[target] += 1

    queue = [node_id for node_id, count in indegree.items() if count == 0]
    ordered: list[dict[str, Any]] = []
    while queue:
        current = queue.pop(0)
        ordered.append(by_id[current])
        for target in edges[current]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)

    return ordered if len(ordered) == len(by_id) else nodes


def _outgoing(connections: list[Any]) -> dict[str, list[tuple[str, str | None]]]:
    graph: dict[str, list[tuple[str, str | None]]] = {}
    for connection in connections:
        pair = _connection_pair(connection)
        if pair is None:
            continue
        source, target, branch = pair
        graph.setdefault(source, []).append((target, branch))
    return graph


def _entry_nodes(nodes: list[dict[str, Any]], connections: list[Any]) -> list[str]:
    ids = [_node_id(node) for node in nodes if _node_id(node)]
    incoming = {node_id: 0 for node_id in ids}
    for connection in connections:
        pair = _connection_pair(connection)
        if pair is None:
            continue
        _source, target, _branch = pair
        if target in incoming:
            incoming[target] += 1
    triggers = [
        _node_id(node)
        for node in nodes
        if _node_type(node) in {"manual_trigger", "webhook", "schedule", "trigger"}
    ]
    return triggers or [node_id for node_id, count in incoming.items() if count == 0]


def _read_path(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def _eval_condition(params: dict[str, Any], context: dict[str, Any]) -> bool:
    left_path = str(params.get("left") or params.get("path") or "").strip()
    operator = str(params.get("operator") or "exists").strip().lower()
    expected = params.get("right", params.get("value"))
    actual = _read_path(context, left_path) if left_path else context
    if operator in {"exists", "present"}:
        return actual is not None
    if operator in {"missing", "not_exists"}:
        return actual is None
    if operator in {"eq", "equals", "=="}:
        return actual == expected
    if operator in {"ne", "not_equals", "!="}:
        return actual != expected
    if operator in {"contains"}:
        return str(expected) in str(actual)
    if operator in {"gt", ">"}:
        return float(actual) > float(expected)
    if operator in {"lt", "<"}:
        return float(actual) < float(expected)
    return bool(actual)


def _merge_data(context: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    mode = str(params.get("mode") or "merge").lower()
    fields = params.get("fields") or params.get("data") or {}
    if not isinstance(fields, dict):
        fields = {"value": fields}
    if mode == "replace":
        return dict(fields)
    return {**context, **fields}


async def execute_workflow_graph(
    workflow: Workflow, payload: dict[str, Any]
) -> tuple[RouterDecision, list[dict[str, Any]], dict[str, Any]]:
    """Execute a saved graph from its trigger/start nodes and return node reports."""
    nodes = _as_node_list(workflow.nodes)
    by_id = {_node_id(node): node for node in nodes if _node_id(node)}
    graph = _outgoing(workflow.connections)
    queue = _entry_nodes(nodes, workflow.connections)
    visited_edges: set[tuple[str, str | None]] = set()
    reports: list[dict[str, Any]] = []
    context: dict[str, Any] = {"payload": payload}
    actions: list[ActionInstruction] = []

    while queue:
        node_id = queue.pop(0)
        node = by_id.get(node_id)
        if node is None:
            continue
        node_type = _node_type(node)
        params = _node_params(node)
        name = str(node.get("name") or node_type)
        next_branch: str | None = None

        if node_type in {"manual_trigger", "webhook", "schedule", "trigger"}:
            report = ActionResult.model_construct(
                type="trigger", success=True, output={"payload": payload}, duration_ms=0
            )
        elif node_type == "set":
            context = _merge_data(context, params)
            report = ActionResult.model_construct(
                type="set", success=True, output={"context": context}, duration_ms=0
            )
        elif node_type == "if":
            passed = _eval_condition(params, context)
            next_branch = "true" if passed else "false"
            report = ActionResult.model_construct(
                type="if", success=True, output={"condition": passed, "branch": next_branch}, duration_ms=0
            )
        else:
            action = ActionInstruction(type=node_type, params={**params, "context": context}, name=name)
            actions.append(action)
            report = await execute_action(action)

        reports.append(
            {
                "node_id": node_id,
                "node_name": name,
                "type": report.type,
                "success": report.success,
                "output": report.output,
                "error": report.error,
                "duration_ms": report.duration_ms,
            }
        )

        if not report.success:
            continue
        for target, branch in graph.get(node_id, []):
            if next_branch and branch and branch != next_branch:
                continue
            edge_key = (target, branch)
            if edge_key not in visited_edges:
                visited_edges.add(edge_key)
                queue.append(target)

    decision = RouterDecision(
        intent="saved workflow",
        confidence=1.0,
        summary=f"Run saved workflow '{workflow.name}'.",
        actions=actions,
    )
    return decision, reports, context


def workflow_to_decision(workflow: Workflow) -> RouterDecision:
    """Convert stored workflow graph JSON into executable actions."""
    nodes = _as_node_list(workflow.nodes)
    ordered = _topological_order(nodes, workflow.connections)
    actions: list[ActionInstruction] = []
    for node in ordered:
        node_type = _node_type(node)
        if node_type in {"manual_trigger", "webhook", "schedule", "trigger"}:
            continue
        actions.append(
            ActionInstruction(
                type=node_type,
                params=_node_params(node),
                name=str(node.get("name") or node_type),
            )
        )
    return RouterDecision(
        intent="saved workflow",
        confidence=1.0,
        summary=f"Run saved workflow '{workflow.name}'.",
        actions=actions,
    )


async def run_saved_workflow(workflow: Workflow, payload: dict[str, Any]) -> dict[str, Any]:
    """Execute a saved workflow and return a compact run report."""
    t0 = time.perf_counter()
    decision, action_results, context = await execute_workflow_graph(workflow, payload)
    status = "Success" if all(r["success"] for r in action_results) else "Failed"
    processing_ms = int((time.perf_counter() - t0) * 1000)
    error_message = None
    if status == "Failed":
        failed = [r["node_id"] for r in action_results if not r["success"]]
        error_message = f"action(s) failed: {failed}"

    factory = get_session_factory()
    async with factory() as session:
        row = TransactionLog(
            workflow_name=workflow.name,
            status=status,
            raw_payload=payload or {"manual": True},
            ai_output=decision.model_dump(),
            action_results=action_results,
            error_message=error_message,
            processing_ms=processing_ms,
            http_status=200,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)

    return {
        "workflow_id": workflow.id,
        "workflow_name": workflow.name,
        "transaction_id": row.id,
        "status": status,
        "ai_output": decision.model_dump(),
        "action_results": action_results,
        "context": context,
        "processing_ms": processing_ms,
    }

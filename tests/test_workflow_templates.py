"""Tests for built-in workflow templates."""

from __future__ import annotations

from httpx import ASGITransport, AsyncClient

from app.services.workflow_templates import get_template, list_templates


def test_templates_have_executable_graph_shape():
    templates = list_templates()
    assert templates
    for template in templates:
        assert template["id"]
        assert template["name"]
        assert isinstance(template["nodes"], dict)
        assert isinstance(template["connections"], list)
        node_ids = set(template["nodes"])
        for connection in template["connections"]:
            assert connection["source"] in node_ids
            assert connection["target"] in node_ids


def test_get_template_by_id():
    template = get_template("critical-alert-to-slack")
    assert template is not None
    assert template["category"] == "Incident Response"
    assert "slack" in template["nodes"]


async def test_template_list_endpoint(fresh_db):
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/workflow-templates")

    assert resp.status_code == 200
    data = resp.json()
    assert any(template["id"] == "webhook-to-google-sheets" for template in data)


async def test_template_detail_endpoint(fresh_db):
    transport = ASGITransport(app=__import__("main").app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/workflow-templates/api-call-with-audit")

    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "HTTP API Call with Audit"
    assert "http" in data["nodes"]

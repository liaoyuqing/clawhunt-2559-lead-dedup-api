"""OpenAPI contract of the three delivered endpoints."""
from __future__ import annotations


def test_healthz(client) -> None:
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["service"] == "sai-lead-dedup"


def test_openapi_documents_core_paths(client) -> None:
    spec = client.get("/openapi.json").json()
    assert spec["info"]["title"] == "Member-space lead dedup API"
    paths = spec["paths"]
    assert "post" in paths["/api/sai/leads/{lead_id}/dedup"]
    assert "get" in paths["/api/sai/leads/{lead_id}/duplicates"]
    resolve = paths["/api/sai/leads/{lead_id}/duplicates/{candidate_id}/resolve"]
    assert "post" in resolve


def test_resolve_request_action_enum(client) -> None:
    spec = client.get("/openapi.json").json()
    schema = spec["components"]["schemas"]["ResolveRequest"]
    assert schema["properties"]["action"]["enum"] == ["merge", "link", "not_duplicate", "later"]


def test_resolve_response_exposes_review_fields(client) -> None:
    spec = client.get("/openapi.json").json()
    schema = spec["components"]["schemas"]["ResolveResponse"]
    for field in ("status", "review_level", "review_task_id", "crm_request_id", "deferred_until"):
        assert field in schema["properties"]


def test_dedup_response_exposes_status_fields(client) -> None:
    spec = client.get("/openapi.json").json()
    schema = spec["components"]["schemas"]["DedupScanResponse"]
    for field in ("status", "candidate_count", "ai_needed_count", "task_id", "items"):
        assert field in schema["properties"]


def test_resolve_on_unknown_lead_returns_404(client) -> None:
    response = client.post(
        "/api/sai/leads/00000000-0000-0000-0000-000000000000/duplicates/"
        "00000000-0000-0000-0000-000000000000/resolve",
        json={"action": "merge"},
    )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"

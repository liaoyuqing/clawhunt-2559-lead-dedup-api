"""Lead intake: the CRM event stub must reuse the lead.created event."""
from __future__ import annotations

from uuid import UUID, uuid4

from app.models import Lead
from conftest import BASE_LEAD, SALES_HEADERS, create, lead_payload


def test_first_lead_returns_no_duplicates(client) -> None:
    body = create(client, lead_payload(**BASE_LEAD))
    assert body["dedup"]["status"] == "no_duplicates"
    assert body["dedup"]["candidate_count"] == 0
    assert body["dedup"]["task_id"] is None
    assert body["org_id"] == "org-test-space"
    assert body["site_id"] == "site-test-a"


def test_lead_created_handler_is_registered(app) -> None:
    assert app.state.event_bus.handler_count("lead.created") == 1


def test_intake_with_rule_hit_completes_without_ai_task(client) -> None:
    create(client, lead_payload(**BASE_LEAD))
    body = create(client, lead_payload(company_name="星澜智造科技昆山有限公司"))
    assert body["dedup"]["status"] == "completed"
    assert body["dedup"]["candidate_count"] == 1
    assert body["dedup"]["task_id"] is None
    assert body["dedup"]["items"][0]["tier"] == "same_entity"


def test_intake_with_fuzzy_candidate_queues_and_runs_ai(client) -> None:
    create(client, lead_payload(**BASE_LEAD))
    body = create(
        client,
        lead_payload(company_name="星澜智造机械（昆山）有限公司", contact_phone="0512-5700 3322"),
    )
    assert body["dedup"]["status"] == "queued"
    assert body["dedup"]["ai_needed_count"] == 1
    task_id = body["dedup"]["task_id"]
    assert task_id is not None
    task = client.get("/api/sai/dedup/tasks/" + task_id, headers=SALES_HEADERS).json()
    assert task["status"] == "done"
    assert task["attempts"] == 1


def test_intake_normalizes_stored_values(client, db) -> None:
    body = create(client, lead_payload(**BASE_LEAD))
    lead = db.get(Lead, UUID(body["lead_id"]))
    assert lead.normalized_name == "星澜智造科技昆山"
    assert lead.contact_phone == "51257001234"
    assert lead.website_domain == "xinglan-robot.example"
    assert lead.credit_code == "91320583MA1XK9L20A"


def test_unknown_lead_returns_404(client) -> None:
    response = client.post("/api/sai/leads/" + str(uuid4()) + "/dedup", headers=SALES_HEADERS)
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"


def test_empty_company_name_is_rejected(client) -> None:
    response = client.post("/api/sai/leads", json={"company_name": ""}, headers=SALES_HEADERS)
    assert response.status_code == 422

"""POST .../resolve with action=merge, including the L2 review gate."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select

from app.models import Lead, MergeRequest, ReviewTask
from conftest import (
    SALES_HEADERS,
    SUPERVISOR_HEADERS,
    create,
    duplicates,
    lead_payload,
    scan,
    seed_duplicate_pool,
)


def _resolve(client, lead_id, candidate_id, payload, headers=None):
    return client.post(
        "/api/sai/leads/" + lead_id + "/duplicates/" + candidate_id + "/resolve",
        json=payload,
        headers=headers or SALES_HEADERS,
    )


def _prepare(client):
    seeded = seed_duplicate_pool(client)
    scan(client, seeded["base_id"])
    return seeded


def _item(client, lead_id, candidate_lead_id):
    body = duplicates(client, lead_id)
    return next(item for item in body["items"] if item["candidate_lead_id"] == candidate_lead_id)


def _signed_pair(client):
    signed = create(
        client,
        lead_payload(company_name="恒益精密部件（苏州）有限公司", contact_phone="0512-6800 2200", customer_status="signed"),
    )
    prospect = create(
        client,
        lead_payload(company_name="恒益精密部件苏州有限公司", contact_phone="0512-6800 2211"),
    )
    item = _item(client, prospect["lead_id"], signed["lead_id"])
    return signed, prospect, item


def test_merge_l1_submits_crm_request(client, app, db) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    response = _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "merge", "note": "同一主体"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "resolved"
    assert body["review_level"] == "L1"
    assert body["action"] == "merge"
    assert body["crm_request_id"].startswith("crm-mrg-")
    assert app.state.crm_client.calls[-1]["review_level"] == "L1"
    assert app.state.crm_client.calls[-1]["lead_id"] == seeded["base_id"]
    row = db.execute(select(MergeRequest)).scalars().one()
    assert row.crm_request_id == body["crm_request_id"]
    assert row.status == "submitted"
    remaining = {entry["candidate_id"] for entry in duplicates(client, seeded["base_id"])["items"]}
    assert item["candidate_id"] not in remaining


def test_merge_does_not_change_crm_fields(client, db) -> None:
    seeded = _prepare(client)
    base_before = db.get(Lead, UUID(seeded["base_id"]))
    target_before = db.get(Lead, UUID(seeded["same_name_id"]))
    snapshot = (base_before.company_name, base_before.contact_phone, base_before.deleted_at)
    target_snapshot = (target_before.company_name, target_before.deleted_at)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    assert _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "merge"}).status_code == 200
    db.expire_all()
    base_after = db.get(Lead, UUID(seeded["base_id"]))
    target_after = db.get(Lead, UUID(seeded["same_name_id"]))
    assert (base_after.company_name, base_after.contact_phone, base_after.deleted_at) == snapshot
    assert (target_after.company_name, target_after.deleted_at) == target_snapshot


def test_merge_on_signed_customer_escalates_to_l2(client, app, db) -> None:
    _, prospect, item = _signed_pair(client)
    response = _resolve(client, prospect["lead_id"], item["candidate_id"], {"action": "merge"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending_review"
    assert body["review_level"] == "L2"
    assert body["review_task_id"] is not None
    assert app.state.crm_client.calls == []
    task = db.get(ReviewTask, UUID(body["review_task_id"]))
    assert task.status == "pending"
    assert task.level == "L2"
    listed = duplicates(client, prospect["lead_id"])["items"]
    assert listed[0]["status"] == "pending_review"


def test_supervisor_approval_submits_the_merge(client, app, db) -> None:
    _, prospect, item = _signed_pair(client)
    pending = _resolve(client, prospect["lead_id"], item["candidate_id"], {"action": "merge"}).json()
    response = client.post(
        "/api/sai/dedup/review-tasks/" + pending["review_task_id"] + "/decision",
        json={"decision": "approve", "note": "主管核验通过"},
        headers=SUPERVISOR_HEADERS,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "approved"
    assert body["candidate_status"] == "resolved"
    assert body["crm_request_id"].startswith("crm-mrg-")
    assert app.state.crm_client.calls[-1]["review_level"] == "L2"
    task = db.get(ReviewTask, UUID(pending["review_task_id"]))
    assert task.status == "approved"
    assert task.decided_by == "duty-supervisor-02"
    assert duplicates(client, prospect["lead_id"])["items"] == []


def test_approval_requires_supervisor_role(client) -> None:
    _, prospect, item = _signed_pair(client)
    pending = _resolve(client, prospect["lead_id"], item["candidate_id"], {"action": "merge"}).json()
    response = client.post(
        "/api/sai/dedup/review-tasks/" + pending["review_task_id"] + "/decision",
        json={"decision": "approve"},
        headers=SALES_HEADERS,
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "forbidden"


def test_rejection_reopens_the_candidate(client, db) -> None:
    _, prospect, item = _signed_pair(client)
    pending = _resolve(client, prospect["lead_id"], item["candidate_id"], {"action": "merge"}).json()
    response = client.post(
        "/api/sai/dedup/review-tasks/" + pending["review_task_id"] + "/decision",
        json={"decision": "reject", "note": "主体不同"},
        headers=SUPERVISOR_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "rejected"
    assert body["candidate_status"] == "open"
    listed = duplicates(client, prospect["lead_id"])["items"]
    assert listed[0]["status"] == "open"


def test_second_resolve_on_same_pair_conflicts(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    assert _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "merge"}).status_code == 200
    response = _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "link"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "candidate_not_open"


def test_merge_audit_carries_operator_and_pair(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "merge"})
    audit = client.get("/api/sai/leads/" + seeded["base_id"] + "/dedup/audit", headers=SALES_HEADERS).json()
    entry = next(row for row in audit["items"] if row["action"] == "resolve.merge")
    assert entry["actor_id"] == "sales-rep-014"
    assert entry["actor_role"] == "sales_rep"
    assert entry["candidate_id"] == item["candidate_id"]
    assert entry["candidate_lead_id"] == seeded["same_name_id"]
    assert entry["review_level"] == "L1"

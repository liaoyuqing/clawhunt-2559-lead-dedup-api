"""POST /api/sai/leads/{lead_id}/dedup behaviour."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select

from app.models import DedupCandidate, DedupRun, DedupTask
from conftest import (
    BASE_LEAD,
    SALES_HEADERS,
    create,
    duplicates,
    lead_payload,
    scan,
    seed_duplicate_pool,
)


def test_single_lead_yields_no_duplicates(client) -> None:
    body = create(client, lead_payload(**BASE_LEAD))
    result = scan(client, body["lead_id"])
    assert result["status"] == "no_duplicates"
    assert result["candidate_count"] == 0
    assert result["ai_needed_count"] == 0
    assert result["items"] == []


def test_rule_only_pool_completes_without_task(client) -> None:
    first = create(client, lead_payload(**BASE_LEAD))
    create(client, lead_payload(company_name="星澜智造科技昆山有限公司"))
    result = scan(client, first["lead_id"])
    assert result["status"] == "completed"
    assert result["task_id"] is None
    assert result["candidate_count"] == 1


def test_needs_ai_pool_is_queued_then_judged(client) -> None:
    seeded = seed_duplicate_pool(client)
    result = scan(client, seeded["base_id"])
    assert result["status"] == "queued"
    assert result["task_id"] is not None
    assert result["ai_needed_count"] >= 1
    listed = duplicates(client, seeded["base_id"])
    by_lead = {item["candidate_lead_id"]: item for item in listed["items"]}
    fuzzy = by_lead[seeded["fuzzy_id"]]
    assert fuzzy["ai_status"] == "judged"
    assert fuzzy["ai_relation"] == "uncertain"
    assert fuzzy["ai_confidence"] == 0.55


def test_rescan_is_idempotent(client, db) -> None:
    seeded = seed_duplicate_pool(client)
    scan(client, seeded["base_id"])
    scan(client, seeded["base_id"])
    pairs = db.execute(
        select(func.count()).select_from(DedupCandidate).where(
            DedupCandidate.lead_id == UUID(seeded["base_id"])
        )
    ).scalar_one()
    assert pairs == 6
    runs = db.execute(
        select(func.count()).select_from(DedupRun).where(
            DedupRun.lead_id == UUID(seeded["base_id"])
        )
    ).scalar_one()
    assert runs == 3


def test_task_row_is_recorded_for_ai_pass(client, db) -> None:
    seeded = seed_duplicate_pool(client)
    result = scan(client, seeded["base_id"])
    task_id = result["task_id"]
    tasks = db.execute(
        select(DedupTask).where(DedupTask.status == "done")
    ).scalars().all()
    assert any(str(task.id) == task_id for task in tasks)


def test_scan_writes_audit_row(client) -> None:
    seeded = seed_duplicate_pool(client)
    scan(client, seeded["base_id"])
    audit = client.get(
        "/api/sai/leads/" + seeded["base_id"] + "/dedup/audit", headers=SALES_HEADERS
    ).json()
    actions = [item["action"] for item in audit["items"]]
    assert "dedup.scan" in actions
    scan_entry = next(item for item in audit["items"] if item["action"] == "dedup.scan")
    assert scan_entry["actor_id"] == "sales-rep-014"

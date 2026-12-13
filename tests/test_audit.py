"""Audit trail content and scoping."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.models import AuditLog
from conftest import SALES_HEADERS, create, duplicates, lead_payload, scan, seed_duplicate_pool


def _prepare(client):
    seeded = seed_duplicate_pool(client)
    scan(client, seeded["base_id"])
    return seeded


def _item(client, lead_id, candidate_lead_id):
    body = duplicates(client, lead_id)
    return next(item for item in body["items"] if item["candidate_lead_id"] == candidate_lead_id)


def _audit(client, lead_id):
    return client.get("/api/sai/leads/" + lead_id + "/dedup/audit", headers=SALES_HEADERS).json()


def test_audit_lists_scan_and_resolution(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    client.post(
        "/api/sai/leads/" + seeded["base_id"] + "/duplicates/" + item["candidate_id"] + "/resolve",
        json={"action": "merge"},
        headers=SALES_HEADERS,
    )
    body = _audit(client, seeded["base_id"])
    actions = {entry["action"] for entry in body["items"]}
    assert {"dedup.scan", "resolve.merge"} <= actions
    scan_entry = next(entry for entry in body["items"] if entry["action"] == "dedup.scan")
    assert scan_entry["actor_id"] == "sales-rep-014"
    assert scan_entry["actor_role"] == "sales_rep"
    assert scan_entry["lead_id"] == seeded["base_id"]
    assert scan_entry["detail"]["candidate_count"] == 6


def test_audit_resolution_carries_ai_verdict(client) -> None:
    seeded = _prepare(client)
    fuzzy = _item(client, seeded["base_id"], seeded["fuzzy_id"])
    assert fuzzy["ai_relation"] == "uncertain"
    client.post(
        "/api/sai/leads/" + seeded["base_id"] + "/duplicates/" + fuzzy["candidate_id"] + "/resolve",
        json={"action": "merge"},
        headers=SALES_HEADERS,
    )
    entry = next(row for row in _audit(client, seeded["base_id"])["items"] if row["action"] == "resolve.merge")
    assert entry["ai_relation"] == "uncertain"
    assert entry["ai_confidence"] == 0.55
    assert entry["rule_relation"] == "uncertain"


def test_audit_is_scoped_to_one_lead(client) -> None:
    seeded = _prepare(client)
    other = create(client, lead_payload(company_name="云衢物流（苏州）有限公司", contact_phone="0512-7000 8888"))
    other_audit = _audit(client, other["lead_id"])
    assert other_audit["total"] == 1
    assert other_audit["items"][0]["action"] == "dedup.scan"
    assert other_audit["items"][0]["lead_id"] == other["lead_id"]
    base_audit = _audit(client, seeded["base_id"])
    assert base_audit["total"] >= 1
    assert all(entry["lead_id"] == seeded["base_id"] for entry in base_audit["items"])


def test_audit_is_ordered_newest_first(client, db) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    client.post(
        "/api/sai/leads/" + seeded["base_id"] + "/duplicates/" + item["candidate_id"] + "/resolve",
        json={"action": "link"},
        headers=SALES_HEADERS,
    )
    older = datetime.now(timezone.utc) - timedelta(hours=3)
    db.execute(
        update(AuditLog).where(AuditLog.action == "dedup.scan").values(created_at=older)
    )
    db.commit()
    items = _audit(client, seeded["base_id"])["items"]
    assert items[0]["action"] == "resolve.link"
    stamps = [datetime.fromisoformat(entry["created_at"]) for entry in items]
    assert stamps == sorted(stamps, reverse=True)

"""Resolve actions: link, not_duplicate (exclusion) and later (7 day defer)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select

from app.models import DedupCandidate, DedupExclusion, LeadRelation
from conftest import SALES_HEADERS, duplicates, scan, seed_duplicate_pool


def _prepare(client):
    seeded = seed_duplicate_pool(client)
    scan(client, seeded["base_id"])
    return seeded


def _item(client, lead_id, candidate_lead_id):
    body = duplicates(client, lead_id)
    return next(item for item in body["items"] if item["candidate_lead_id"] == candidate_lead_id)


def _resolve(client, lead_id, candidate_id, payload):
    return client.post(
        "/api/sai/leads/" + lead_id + "/duplicates/" + candidate_id + "/resolve",
        json=payload,
        headers=SALES_HEADERS,
    )


def test_link_creates_affiliated_relation(client, db) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["affiliated_id"])
    response = _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "link", "note": "同一集团"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "resolved"
    assert body["action"] == "link"
    relation = db.execute(select(LeadRelation)).scalars().one()
    assert str(relation.lead_id) == seeded["base_id"]
    assert str(relation.related_lead_id) == seeded["affiliated_id"]
    assert relation.relation_type == "affiliated"
    assert duplicates(client, seeded["base_id"])["total"] == 5


def test_link_is_written_once(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["affiliated_id"])
    assert _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "link"}).status_code == 200
    second = _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "link"})
    assert second.status_code == 409


def test_link_resolution_is_audited(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["affiliated_id"])
    _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "link"})
    audit = client.get("/api/sai/leads/" + seeded["base_id"] + "/dedup/audit", headers=SALES_HEADERS).json()
    entry = next(row for row in audit["items"] if row["action"] == "resolve.link")
    assert entry["rule_relation"] == "affiliated"
    assert entry["ai_relation"] is None
    assert entry["candidate_lead_id"] == seeded["affiliated_id"]


def test_not_duplicate_writes_canonical_exclusion(client, db) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_phone_id"])
    response = _resolve(
        client, seeded["base_id"], item["candidate_id"], {"action": "not_duplicate", "note": "同名不同主体"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "resolved"
    exclusion = db.execute(select(DedupExclusion)).scalars().one()
    expected = sorted([seeded["base_id"], seeded["same_phone_id"]])
    assert [str(exclusion.lead_id_a), str(exclusion.lead_id_b)] == expected
    assert exclusion.reason == "同名不同主体"


def test_not_duplicate_pair_never_surfaces_again(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_phone_id"])
    _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "not_duplicate"})
    assert duplicates(client, seeded["base_id"])["total"] == 5
    scan(client, seeded["base_id"])
    after = duplicates(client, seeded["base_id"])
    assert after["total"] == 5
    assert all(entry["candidate_lead_id"] != seeded["same_phone_id"] for entry in after["items"])


def test_not_duplicate_is_audited_with_pair(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_phone_id"])
    _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "not_duplicate"})
    audit = client.get("/api/sai/leads/" + seeded["base_id"] + "/dedup/audit", headers=SALES_HEADERS).json()
    entry = next(row for row in audit["items"] if row["action"] == "resolve.not_duplicate")
    assert entry["candidate_lead_id"] == seeded["same_phone_id"]


def test_later_defers_the_pair_for_seven_days(client, db) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["affiliated_id"])
    before = datetime.now(timezone.utc)
    response = _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "later", "note": "等对方回复"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "deferred"
    deferred_until = datetime.fromisoformat(body["deferred_until"])
    delta = deferred_until - before
    assert timedelta(days=6, hours=23) < delta < timedelta(days=7, minutes=5)
    row = db.get(DedupCandidate, UUID(item["candidate_id"]))
    assert row.status == "deferred"
    assert duplicates(client, seeded["base_id"])["total"] == 5


def test_deferred_pair_returns_after_the_window(client, db) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["affiliated_id"])
    _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "later"})
    row = db.get(DedupCandidate, UUID(item["candidate_id"]))
    row.deferred_until = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    listed = duplicates(client, seeded["base_id"])
    assert listed["total"] == 6
    visible = next(entry for entry in listed["items"] if entry["candidate_id"] == item["candidate_id"])
    assert visible["status"] == "deferred"


def test_later_is_audited_with_window(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["affiliated_id"])
    _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "later"})
    audit = client.get("/api/sai/leads/" + seeded["base_id"] + "/dedup/audit", headers=SALES_HEADERS).json()
    entry = next(row for row in audit["items"] if row["action"] == "resolve.later")
    assert entry["candidate_lead_id"] == seeded["affiliated_id"]


def test_unknown_action_is_rejected(client) -> None:
    seeded = _prepare(client)
    item = _item(client, seeded["base_id"], seeded["same_name_id"])
    response = _resolve(client, seeded["base_id"], item["candidate_id"], {"action": "ignore"})
    assert response.status_code == 422


def test_unknown_candidate_returns_404(client) -> None:
    seeded = _prepare(client)
    response = _resolve(
        client, seeded["base_id"], "00000000-0000-0000-0000-000000000000", {"action": "merge"}
    )
    assert response.status_code == 404

"""GET /api/sai/leads/{lead_id}/duplicates ordering and content."""
from __future__ import annotations

from uuid import uuid4

from app.models import TIER_RANK, TIER_ORDER
from conftest import BASE_LEAD, SALES_HEADERS, create, duplicates, lead_payload, scan, seed_duplicate_pool


def _listed(client):
    seeded = seed_duplicate_pool(client)
    scan(client, seeded["base_id"])
    return seeded, duplicates(client, seeded["base_id"])


def test_items_are_sorted_by_tier(client) -> None:
    seeded, body = _listed(client)
    tiers = [item["tier"] for item in body["items"]]
    ranks = [TIER_RANK[tier] for tier in tiers]
    assert ranks == sorted(ranks)
    assert body["total"] == 6
    assert tiers[0] == "exact"
    assert tiers[-1] == "uncertain"
    assert set(tiers) == set(TIER_ORDER)


def test_counts_match_the_item_list(client) -> None:
    _, body = _listed(client)
    assert sum(body["counts"].values()) == body["total"]
    for tier, count in body["counts"].items():
        assert count == len([item for item in body["items"] if item["tier"] == tier])


def test_rule_hits_are_exposed(client) -> None:
    seeded, body = _listed(client)
    exact = next(item for item in body["items"] if item["candidate_lead_id"] == seeded["exact_id"])
    assert "credit_code" in exact["rule_hits"]
    assert exact["rule_relation"] == "exact"


def test_ai_verdict_is_merged_into_the_rule_result(client) -> None:
    seeded, body = _listed(client)
    upgraded = next(item for item in body["items"] if item["candidate_lead_id"] == seeded["ai_upgrade_id"])
    assert upgraded["rule_relation"] == "uncertain"
    assert upgraded["tier"] == "same_entity"
    assert upgraded["ai_relation"] == "same_entity"
    assert upgraded["ai_confidence"] == 0.94
    assert upgraded["ai_status"] == "judged"


def test_rule_decided_item_has_no_ai_verdict(client) -> None:
    seeded, body = _listed(client)
    same_name = next(item for item in body["items"] if item["candidate_lead_id"] == seeded["same_name_id"])
    assert same_name["ai_status"] == "not_required"
    assert same_name["ai_relation"] is None


def test_unrelated_lead_is_not_listed(client) -> None:
    seeded, body = _listed(client)
    listed_ids = {item["candidate_lead_id"] for item in body["items"]}
    assert seeded["unrelated_id"] not in listed_ids


def test_item_carries_candidate_company_and_status(client) -> None:
    seeded, body = _listed(client)
    item = next(entry for entry in body["items"] if entry["candidate_lead_id"] == seeded["same_name_id"])
    assert item["company_name"] == "星澜智造科技昆山有限公司"
    assert item["customer_status"] == "prospect"
    assert item["candidate_id"] != item["candidate_lead_id"]


def test_unknown_lead_returns_404(client) -> None:
    response = client.get("/api/sai/leads/" + str(uuid4()) + "/duplicates", headers=SALES_HEADERS)
    assert response.status_code == 404


def test_scan_of_signed_target_marks_customer_status(client) -> None:
    signed = create(
        client,
        lead_payload(
            company_name="恒益精密部件（苏州）有限公司",
            contact_phone="0512-6800 2200",
            customer_status="signed",
        ),
    )
    prospect = create(
        client,
        lead_payload(
            company_name="恒益精密部件苏州有限公司",
            contact_phone="0512-6800 2211",
        ),
    )
    body = duplicates(client, prospect["lead_id"])
    assert body["items"][0]["customer_status"] == "signed"
    assert body["items"][0]["candidate_lead_id"] == signed["lead_id"]

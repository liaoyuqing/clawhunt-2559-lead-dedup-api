"""Recall rules: an indexed SQL prefilter plus deterministic tier assignment.

The prefilter uses equality on the normalised columns (name, credit code, phone,
e-mail, company domain, parent group) and a short name prefix for fuzzy matches,
so the fuzzy comparison only runs over a bounded pool.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    DedupExclusion,
    Lead,
    TIER_AFFILIATED,
    TIER_EXACT,
    TIER_ORDER,
    TIER_RANK,
    TIER_SAME_ENTITY,
    TIER_UNCERTAIN,
)
from app.services.normalize import (
    corporate_domain,
    name_similarity,
    normalize_address,
    normalize_domain,
    normalize_email,
    normalize_name,
    normalize_phone,
)

PREFIX_LENGTH = 4


@dataclass
class RecalledPair:
    candidate_lead_id: object
    rule_relation: str
    rule_hits: list[str] = field(default_factory=list)
    name_similarity: float = 0.0
    ai_needed: bool = False


def pair_key(left, right) -> tuple[str, str]:
    """Ordered pair key so both directions share one exclusion row."""
    first, second = sorted((str(left), str(right)))
    return first, second


def pair_ids(left, right) -> tuple:
    """Ordered pair as UUID values, ready to bind on ``Uuid`` columns."""
    from uuid import UUID

    first, second = pair_key(left, right)
    return UUID(first), UUID(second)


def excluded_pair_keys(session: Session, lead_id) -> set[tuple[str, str]]:
    rows = session.execute(
        select(DedupExclusion.lead_id_a, DedupExclusion.lead_id_b).where(
            DedupExclusion.deleted_at.is_(None),
            or_(DedupExclusion.lead_id_a == lead_id, DedupExclusion.lead_id_b == lead_id),
        )
    ).all()
    return {(str(row[0]), str(row[1])) for row in rows}


def candidate_pool(session: Session, lead: Lead) -> list[Lead]:
    conditions = []
    if lead.normalized_name:
        conditions.append(Lead.normalized_name == lead.normalized_name)
        conditions.append(Lead.normalized_name.like(lead.normalized_name[:PREFIX_LENGTH] + "%"))
    if lead.credit_code:
        conditions.append(Lead.credit_code == lead.credit_code)
    if lead.contact_phone:
        conditions.append(Lead.contact_phone == lead.contact_phone)
    if lead.contact_email:
        conditions.append(Lead.contact_email == lead.contact_email)
    if lead.website_domain:
        conditions.append(Lead.website_domain == lead.website_domain)
    if lead.parent_group_id:
        conditions.append(Lead.parent_group_id == lead.parent_group_id)
    if not conditions:
        return []
    stmt = select(Lead).where(
        Lead.org_id == lead.org_id,
        Lead.deleted_at.is_(None),
        Lead.id != lead.id,
        or_(*conditions),
    )
    return list(session.execute(stmt).scalars())


def evaluate_pair(lead: Lead, other: Lead, threshold: float) -> RecalledPair | None:
    """Apply the rule set to one pair and pick its tier by precedence."""
    hits: list[str] = []
    name_self = lead.normalized_name or normalize_name(lead.company_name)
    name_other = other.normalized_name or normalize_name(other.company_name)
    similarity = name_similarity(name_self, name_other)

    same_credit = bool(lead.credit_code and other.credit_code and lead.credit_code == other.credit_code)
    same_name = bool(name_self and name_self == name_other)
    address_self = normalize_address(lead.address)
    address_other = normalize_address(other.address)
    same_address = bool(address_self and address_self == address_other)
    phone_self = normalize_phone(lead.contact_phone)
    phone_other = normalize_phone(other.contact_phone)
    same_phone = bool(phone_self and phone_self == phone_other)
    email_self = normalize_email(lead.contact_email)
    email_other = normalize_email(other.contact_email)
    same_email = bool(email_self and email_self == email_other)
    same_group = bool(lead.parent_group_id and lead.parent_group_id == other.parent_group_id)
    domain_self = corporate_domain(lead.website_domain)
    domain_other = corporate_domain(other.website_domain)
    same_domain = bool(domain_self and domain_self == domain_other)

    if same_credit:
        hits.append("credit_code")
    if same_name:
        hits.append("company_name")
    if same_name and same_address:
        hits.append("address")
    if same_phone:
        hits.append("contact_phone")
    if same_email:
        hits.append("contact_email")
    if same_group:
        hits.append("parent_group")
    if same_domain:
        hits.append("website_domain")

    if "credit_code" in hits or ("company_name" in hits and "address" in hits):
        return RecalledPair(other.id, TIER_EXACT, hits, similarity, ai_needed=False)
    if "company_name" in hits or "contact_phone" in hits or "contact_email" in hits:
        return RecalledPair(other.id, TIER_SAME_ENTITY, hits, similarity, ai_needed=False)
    if "parent_group" in hits or "website_domain" in hits:
        return RecalledPair(other.id, TIER_AFFILIATED, hits, similarity, ai_needed=False)
    if similarity >= threshold:
        return RecalledPair(other.id, TIER_UNCERTAIN, ["fuzzy_name"], similarity, ai_needed=True)
    return None


def recall(session: Session, lead: Lead, threshold: float) -> list[RecalledPair]:
    """Return recalled pairs, dropping not-duplicate pairs and self matches."""
    blocked = excluded_pair_keys(session, lead.id)
    pairs: list[RecalledPair] = []
    for other in candidate_pool(session, lead):
        if pair_key(lead.id, other.id) in blocked:
            continue
        pair = evaluate_pair(lead, other, threshold)
        if pair is not None:
            pairs.append(pair)
    pairs.sort(key=lambda item: TIER_RANK[item.rule_relation])
    return pairs


__all__ = [
    "PREFIX_LENGTH",
    "RecalledPair",
    "TIER_ORDER",
    "candidate_pool",
    "evaluate_pair",
    "excluded_pair_keys",
    "pair_ids",
    "pair_key",
    "recall",
]

"""Recall execution, candidate persistence and the sorted duplicate list."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CANDIDATE_DEFERRED,
    CANDIDATE_OPEN,
    CANDIDATE_PENDING_REVIEW,
    CANDIDATE_RESOLVED,
    DedupCandidate,
    DedupRun,
    DedupTask,
    Lead,
    TIER_ORDER,
    TIER_RANK,
    TIER_UNCERTAIN,
    utcnow,
)
from app.services import queue as queue_service
from app.services.audit import write_audit
from app.services.events import LEAD_CREATED
from app.services.recall import recall
from app.timeutil import as_aware

STATUS_NO_DUPLICATES = "no_duplicates"
STATUS_QUEUED = "queued"
STATUS_COMPLETED = "completed"


@dataclass
class ScanOutcome:
    run: DedupRun
    status: str
    task: DedupTask | None = None
    candidates: list[DedupCandidate] = field(default_factory=list)


def _upsert_candidate(session: Session, *, lead: Lead, pair, run: DedupRun, existing: dict) -> DedupCandidate:
    row = existing.get(str(pair.candidate_lead_id))
    if row is None:
        row = DedupCandidate(
            org_id=lead.org_id,
            site_id=lead.site_id,
            created_by=lead.created_by,
            lead_id=lead.id,
            candidate_lead_id=pair.candidate_lead_id,
            rule_relation=pair.rule_relation,
            rule_hits=list(pair.rule_hits),
            name_similarity=pair.name_similarity,
            tier=pair.rule_relation,
            status=CANDIDATE_OPEN,
            ai_status="pending" if pair.ai_needed else "not_required",
            run_id=run.id,
        )
        session.add(row)
        session.flush()
        existing[str(pair.candidate_lead_id)] = row
        return row
    # Already handled pairs keep their outcome; a rescan never reopens them.
    if row.status in (CANDIDATE_RESOLVED, CANDIDATE_PENDING_REVIEW):
        return row
    row.run_id = run.id
    row.rule_relation = pair.rule_relation
    row.rule_hits = list(pair.rule_hits)
    row.name_similarity = pair.name_similarity
    if row.status == CANDIDATE_OPEN:
        row.tier = pair.rule_relation
        if row.ai_status != "judged":
            row.ai_status = "pending" if pair.ai_needed else "not_required"
    elif row.status == CANDIDATE_DEFERRED:
        # A deferred pair keeps the 7 day window but still gets fresh rule data.
        row.tier = pair.rule_relation if row.ai_status != "judged" else row.tier
    session.flush()
    return row


def scan_lead(
    session: Session,
    *,
    settings,
    lead: Lead,
    trigger: str,
    actor,
    ai_gateway,
) -> ScanOutcome:
    """Run recall, persist the pairs, enqueue the AI pass when needed."""
    pairs = recall(session, lead, settings.fuzzy_threshold)
    run = DedupRun(
        org_id=lead.org_id,
        site_id=lead.site_id,
        created_by=actor.actor_id,
        lead_id=lead.id,
        trigger=trigger,
        status=STATUS_COMPLETED,
    )
    session.add(run)
    session.flush()

    existing = {
        str(row.candidate_lead_id): row
        for row in session.execute(
            select(DedupCandidate).where(DedupCandidate.lead_id == lead.id)
        ).scalars()
    }
    rows = [_upsert_candidate(session, lead=lead, pair=pair, run=run, existing=existing) for pair in pairs]
    session.flush()

    needs_ai = [
        row
        for row in rows
        if row.status == CANDIDATE_OPEN and row.ai_status == "pending"
    ]
    task = None
    if needs_ai:
        task = queue_service.enqueue_lead_dedup(
            session, lead=lead, run=run, settings=settings, actor_id=actor.actor_id
        )
        status = STATUS_QUEUED
    elif pairs:
        status = STATUS_COMPLETED
    else:
        status = STATUS_NO_DUPLICATES

    run.status = status
    run.candidate_count = len(pairs)
    run.ai_needed_count = len(needs_ai)
    session.flush()

    write_audit(
        session,
        actor=actor,
        action="dedup.scan",
        org_id=lead.org_id,
        site_id=lead.site_id,
        lead_id=lead.id,
        detail={
            "trigger": trigger,
            "status": status,
            "candidate_count": len(pairs),
            "ai_needed_count": len(needs_ai),
            "run_id": str(run.id),
        },
    )
    return ScanOutcome(run=run, status=status, task=task, candidates=rows)


def handle_lead_created(event: dict) -> ScanOutcome:
    """Subscriber for the CRM ``lead.created`` event (registered at startup)."""
    return scan_lead(
        event["session"],
        settings=event["settings"],
        lead=event["lead"],
        trigger=LEAD_CREATED,
        actor=event["actor"],
        ai_gateway=event["ai_gateway"],
    )


def _candidate_lead_map(session: Session, lead_ids: list) -> dict[str, Lead]:
    if not lead_ids:
        return {}
    rows = session.execute(select(Lead).where(Lead.id.in_(lead_ids))).scalars()
    return {str(row.id): row for row in rows}


def candidate_to_item(candidate: DedupCandidate, other: Lead | None) -> dict:
    return {
        "candidate_id": candidate.id,
        "candidate_lead_id": candidate.candidate_lead_id,
        "company_name": other.company_name if other is not None else "",
        "credit_code": other.credit_code if other is not None else None,
        "customer_status": other.customer_status if other is not None else "unknown",
        "tier": candidate.tier,
        "rule_relation": candidate.rule_relation,
        "rule_hits": list(candidate.rule_hits or []),
        "name_similarity": float(candidate.name_similarity or 0.0),
        "ai_status": candidate.ai_status,
        "ai_relation": candidate.ai_relation,
        "ai_confidence": candidate.ai_confidence,
        "ai_model": candidate.ai_model,
        "status": candidate.status,
        "deferred_until": as_aware(candidate.deferred_until),
    }


def visible_candidates(session: Session, *, settings, lead: Lead, now=None) -> list[DedupCandidate]:
    now = now or utcnow()
    rows = list(
        session.execute(
            select(DedupCandidate).where(
                DedupCandidate.lead_id == lead.id,
                DedupCandidate.deleted_at.is_(None),
            )
        ).scalars()
    )
    visible = []
    for row in rows:
        if row.status == CANDIDATE_RESOLVED:
            continue
        if row.status == CANDIDATE_DEFERRED:
            until = as_aware(row.deferred_until)
            if until is not None and until > now:
                continue
        visible.append(row)
    visible.sort(
        key=lambda row: (
            TIER_RANK.get(row.tier, len(TIER_RANK)),
            -(row.ai_confidence if row.ai_confidence is not None else -1.0),
            -(row.name_similarity or 0.0),
            str(row.id),
        )
    )
    return visible


def list_duplicates(session: Session, *, settings, lead: Lead, now=None) -> dict:
    rows = visible_candidates(session, settings=settings, lead=lead, now=now)
    others = _candidate_lead_map(session, [row.candidate_lead_id for row in rows])
    items = [candidate_to_item(row, others.get(str(row.candidate_lead_id))) for row in rows]
    counts = {tier: 0 for tier in TIER_ORDER}
    for item in items:
        counts[item["tier"]] = counts.get(item["tier"], 0) + 1
    return {"lead_id": lead.id, "total": len(items), "counts": counts, "items": items}


def ensure_tier_from_ai(candidate: DedupCandidate, relation: str | None, similarity: float) -> str:
    if relation in TIER_RANK:
        return relation
    return TIER_UNCERTAIN

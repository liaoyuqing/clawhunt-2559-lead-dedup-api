"""Audit trail writer (S2-AUDIT dependency point).

Each business action appends one row with the operator, the action, the
candidate pair and the AI relation/confidence snapshot. The platform audit
service consumes these rows through its own outbox worker.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AuditLog, DedupCandidate


def write_audit(
    session: Session,
    *,
    actor,
    action: str,
    org_id: str,
    site_id: str,
    lead_id=None,
    candidate: DedupCandidate | None = None,
    candidate_lead_id=None,
    review_level: str | None = None,
    detail: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        org_id=org_id,
        site_id=site_id,
        created_by=actor.actor_id,
        actor_id=actor.actor_id,
        actor_role=actor.role,
        action=action,
        lead_id=lead_id,
        candidate_id=candidate.id if candidate is not None else None,
        candidate_lead_id=(
            candidate.candidate_lead_id if candidate is not None else candidate_lead_id
        ),
        rule_relation=candidate.rule_relation if candidate is not None else None,
        ai_relation=candidate.ai_relation if candidate is not None else None,
        ai_confidence=candidate.ai_confidence if candidate is not None else None,
        review_level=review_level,
        detail=detail or {},
    )
    session.add(entry)
    session.flush()
    return entry

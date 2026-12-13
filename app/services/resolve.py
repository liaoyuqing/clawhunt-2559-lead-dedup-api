"""Resolve actions (merge / link / not_duplicate / later) and the L2 review gate."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ConflictError, ForbiddenError, NotFoundError, UpstreamError
from app.models import (
    CANDIDATE_DEFERRED,
    CANDIDATE_OPEN,
    CANDIDATE_PENDING_REVIEW,
    CANDIDATE_RESOLVED,
    DedupCandidate,
    DedupExclusion,
    Lead,
    LeadRelation,
    MergeRequest,
    ReviewTask,
    utcnow,
)
from app.services.actor import actor_can_review_level2
from app.services.audit import write_audit
from app.services.recall import pair_ids, pair_key
from app.timeutil import as_aware

ACTION_MERGE = "merge"
ACTION_LINK = "link"
ACTION_NOT_DUPLICATE = "not_duplicate"
ACTION_LATER = "later"


def _target_lead(session: Session, candidate: DedupCandidate) -> Lead:
    target = session.get(Lead, candidate.candidate_lead_id)
    if target is None:
        raise NotFoundError("candidate lead not found")
    return target


def _guard_open(candidate: DedupCandidate) -> None:
    if candidate.status not in (CANDIDATE_OPEN, CANDIDATE_DEFERRED):
        raise ConflictError(
            "candidate already handled with status " + candidate.status,
            code="candidate_not_open",
        )


def submit_merge_request(
    session: Session,
    *,
    settings,
    crm,
    lead: Lead,
    candidate: DedupCandidate,
    actor,
    review_level: str,
    approved_by: str | None,
    merge_fields: dict | None,
):
    """Ask the CRM to run the field-level merge; this module writes no CRM field."""
    payload = {
        "source_lead_id": str(lead.id),
        "target_lead_id": str(candidate.candidate_lead_id),
        "strategy": "field_level",
        "merge_fields": merge_fields or {"company_name": "prefer_target", "contact_phone": "prefer_source_if_empty"},
        "requested_by": actor.actor_id,
        "review_level": review_level,
    }
    request = MergeRequest(
        org_id=lead.org_id,
        site_id=lead.site_id,
        created_by=actor.actor_id,
        lead_id=lead.id,
        candidate_id=candidate.id,
        review_level=review_level,
        payload=payload,
        approved_by=approved_by,
        status="submitted",
    )
    session.add(request)
    session.flush()
    try:
        result = crm.submit_merge(
            lead_id=lead.id,
            candidate_lead_id=candidate.candidate_lead_id,
            requested_by=actor.actor_id,
            review_level=review_level,
            merge_fields=payload["merge_fields"],
        )
    except Exception as exc:
        request.status = "failed"
        request.error = type(exc).__name__ + ": " + str(exc)[:300]
        request.submitted_at = utcnow()
        session.flush()
        write_audit(
            session,
            actor=actor,
            action="resolve.merge.failed",
            org_id=lead.org_id,
            site_id=lead.site_id,
            lead_id=lead.id,
            candidate=candidate,
            review_level=review_level,
            detail={"error": request.error, "merge_request_id": str(request.id)},
        )
        raise UpstreamError("crm merge request failed") from exc
    request.status = "submitted"
    request.crm_request_id = result.request_id
    request.submitted_at = as_aware(result.submitted_at) or utcnow()
    session.flush()
    return request


def resolve(
    session: Session,
    *,
    settings,
    crm,
    lead: Lead,
    candidate: DedupCandidate,
    action: str,
    actor,
    note: str | None = None,
    merge_fields: dict | None = None,
) -> dict:
    _guard_open(candidate)
    target = _target_lead(session, candidate)
    now = utcnow()
    base = {
        "lead_id": lead.id,
        "candidate_id": candidate.id,
        "action": action,
    }

    if action == ACTION_MERGE:
        signed = target.customer_status == "signed"
        if signed:
            task = ReviewTask(
                org_id=lead.org_id,
                site_id=lead.site_id,
                created_by=actor.actor_id,
                lead_id=lead.id,
                candidate_id=candidate.id,
                level="L2",
                status="pending",
                requested_by=actor.actor_id,
                requested_action=ACTION_MERGE,
            )
            session.add(task)
            session.flush()
            candidate.status = CANDIDATE_PENDING_REVIEW
            candidate.review_task_id = task.id
            candidate.resolution_action = ACTION_MERGE
            entry = write_audit(
                session,
                actor=actor,
                action="resolve.merge.requested",
                org_id=lead.org_id,
                site_id=lead.site_id,
                lead_id=lead.id,
                candidate=candidate,
                review_level="L2",
                detail={
                    "reason": "target_is_signed_customer",
                    "note": note,
                    "review_task_id": str(task.id),
                },
            )
            return {
                **base,
                "status": "pending_review",
                "review_level": "L2",
                "review_task_id": task.id,
                "audit_id": entry.id,
            }
        request = submit_merge_request(
            session,
            settings=settings,
            crm=crm,
            lead=lead,
            candidate=candidate,
            actor=actor,
            review_level="L1",
            approved_by=None,
            merge_fields=merge_fields,
        )
        candidate.status = CANDIDATE_RESOLVED
        candidate.resolution_action = ACTION_MERGE
        candidate.resolved_at = now
        candidate.resolved_by = actor.actor_id
        entry = write_audit(
            session,
            actor=actor,
            action="resolve.merge",
            org_id=lead.org_id,
            site_id=lead.site_id,
            lead_id=lead.id,
            candidate=candidate,
            review_level="L1",
            detail={
                "crm_request_id": request.crm_request_id,
                "merge_request_id": str(request.id),
                "note": note,
            },
        )
        return {
            **base,
            "status": "resolved",
            "review_level": "L1",
            "crm_request_id": request.crm_request_id,
            "audit_id": entry.id,
        }

    if action == ACTION_LINK:
        existing = session.execute(
            select(LeadRelation).where(
                LeadRelation.lead_id == lead.id,
                LeadRelation.related_lead_id == candidate.candidate_lead_id,
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                LeadRelation(
                    org_id=lead.org_id,
                    site_id=lead.site_id,
                    created_by=actor.actor_id,
                    lead_id=lead.id,
                    related_lead_id=candidate.candidate_lead_id,
                    relation_type="affiliated",
                    note=note,
                )
            )
        candidate.status = CANDIDATE_RESOLVED
        candidate.resolution_action = ACTION_LINK
        candidate.resolved_at = now
        candidate.resolved_by = actor.actor_id
        entry = write_audit(
            session,
            actor=actor,
            action="resolve.link",
            org_id=lead.org_id,
            site_id=lead.site_id,
            lead_id=lead.id,
            candidate=candidate,
            detail={"note": note, "relation_type": "affiliated"},
        )
        return {**base, "status": "resolved", "audit_id": entry.id}

    if action == ACTION_NOT_DUPLICATE:
        first, second = pair_ids(lead.id, candidate.candidate_lead_id)
        exclusion = session.execute(
            select(DedupExclusion).where(
                DedupExclusion.lead_id_a == first,
                DedupExclusion.lead_id_b == second,
            )
        ).scalar_one_or_none()
        if exclusion is None:
            session.add(
                DedupExclusion(
                    org_id=lead.org_id,
                    site_id=lead.site_id,
                    created_by=actor.actor_id,
                    lead_id_a=first,
                    lead_id_b=second,
                    reason=note,
                )
            )
        else:
            exclusion.reason = note
            exclusion.deleted_at = None
        candidate.status = CANDIDATE_RESOLVED
        candidate.resolution_action = ACTION_NOT_DUPLICATE
        candidate.resolved_at = now
        candidate.resolved_by = actor.actor_id
        entry = write_audit(
            session,
            actor=actor,
            action="resolve.not_duplicate",
            org_id=lead.org_id,
            site_id=lead.site_id,
            lead_id=lead.id,
            candidate=candidate,
            detail={"exclusion_pair": [str(first), str(second)], "note": note},
        )
        return {**base, "status": "resolved", "audit_id": entry.id}

    if action == ACTION_LATER:
        deferred_until = now + timedelta(days=settings.defer_days)
        candidate.status = CANDIDATE_DEFERRED
        candidate.deferred_until = deferred_until
        candidate.resolution_action = ACTION_LATER
        entry = write_audit(
            session,
            actor=actor,
            action="resolve.later",
            org_id=lead.org_id,
            site_id=lead.site_id,
            lead_id=lead.id,
            candidate=candidate,
            detail={"deferred_until": deferred_until.isoformat(), "note": note},
        )
        return {
            **base,
            "status": "deferred",
            "deferred_until": deferred_until,
            "audit_id": entry.id,
        }

    raise ConflictError("unsupported action " + action, code="unsupported_action")


def decide_review(
    session: Session,
    *,
    settings,
    crm,
    task: ReviewTask,
    decision: str,
    actor,
    note: str | None = None,
) -> dict:
    if not actor_can_review_level2(actor, settings):
        raise ForbiddenError("level 2 review requires a supervisor role")
    if task.status != "pending":
        raise ConflictError("review task already decided", code="review_not_pending")
    candidate = session.get(DedupCandidate, task.candidate_id)
    if candidate is None:
        raise NotFoundError("candidate not found")
    lead = session.get(Lead, task.lead_id)
    if lead is None:
        raise NotFoundError("lead not found")
    now = utcnow()
    task.decided_by = actor.actor_id
    task.decided_at = now
    task.decision_note = note

    if decision == "approve":
        request = submit_merge_request(
            session,
            settings=settings,
            crm=crm,
            lead=lead,
            candidate=candidate,
            actor=actor,
            review_level="L2",
            approved_by=actor.actor_id,
            merge_fields=None,
        )
        candidate.status = CANDIDATE_RESOLVED
        candidate.resolution_action = ACTION_MERGE
        candidate.resolved_at = now
        candidate.resolved_by = actor.actor_id
        task.status = "approved"
        entry = write_audit(
            session,
            actor=actor,
            action="resolve.merge.approved",
            org_id=lead.org_id,
            site_id=lead.site_id,
            lead_id=lead.id,
            candidate=candidate,
            review_level="L2",
            detail={"crm_request_id": request.crm_request_id, "note": note},
        )
        return {
            "review_task_id": task.id,
            "status": "approved",
            "lead_id": lead.id,
            "candidate_id": candidate.id,
            "candidate_status": candidate.status,
            "crm_request_id": request.crm_request_id,
            "audit_id": entry.id,
        }

    candidate.status = CANDIDATE_OPEN
    candidate.resolution_action = None
    candidate.review_task_id = None
    task.status = "rejected"
    entry = write_audit(
        session,
        actor=actor,
        action="resolve.merge.rejected",
        org_id=lead.org_id,
        site_id=lead.site_id,
        lead_id=lead.id,
        candidate=candidate,
        review_level="L2",
        detail={"note": note},
    )
    return {
        "review_task_id": task.id,
        "status": "rejected",
        "lead_id": lead.id,
        "candidate_id": candidate.id,
        "candidate_status": candidate.status,
        "crm_request_id": None,
        "audit_id": entry.id,
    }

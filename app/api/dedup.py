"""Dedup endpoints.

Core endpoints of this work item:
  POST /api/sai/leads/{lead_id}/dedup
  GET  /api/sai/leads/{lead_id}/duplicates
  POST /api/sai/leads/{lead_id}/duplicates/{candidate_id}/resolve
Auxiliary endpoints kept in the same router: lead intake (CRM event stub), the L2
review decision, the audit read model and the queue operations.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_session
from app.errors import NotFoundError, UpstreamError
from app.models import AuditLog, DedupCandidate, DedupTask, Lead, ReviewTask
from app.schemas import (
    AuditItem,
    AuditResponse,
    DedupScanResponse,
    DrainResponse,
    DuplicateItem,
    DuplicatesResponse,
    LeadCreate,
    LeadCreateResponse,
    ResolveRequest,
    ResolveResponse,
    ReviewDecision,
    ReviewDecisionResponse,
    TaskStatusResponse,
)
from app.services import queue as queue_service
from app.services.actor import Actor
from app.services.dedup import candidate_to_item, handle_lead_created, list_duplicates, scan_lead
from app.services.events import LEAD_CREATED
from app.services.leads import create_lead
from app.services.resolve import decide_review, resolve
from app.timeutil import as_aware

router = APIRouter(prefix="/api/sai", tags=["lead-dedup"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_actor(
    request: Request,
    settings: Settings = Depends(get_settings),
    x_actor_id: str = Header(default="sales-rep-001", alias="X-Actor-Id"),
    x_actor_role: str = Header(default="sales_rep", alias="X-Actor-Role"),
) -> Actor:
    """IAM stub: the gateway forwards the authenticated operator and role."""
    return Actor(actor_id=x_actor_id.strip() or "sales-rep-001", role=x_actor_role.strip() or "sales_rep", org_id=settings.org_id)


def _lead_or_404(session: Session, lead_id: UUID, settings: Settings) -> Lead:
    lead = session.get(Lead, lead_id)
    if lead is None or lead.deleted_at is not None or lead.org_id != settings.org_id:
        raise NotFoundError("lead not found")
    return lead


def _schedule_drain(background: BackgroundTasks, request: Request) -> None:
    background.add_task(
        queue_service.drain,
        request.app.state.session_factory,
        settings=request.app.state.settings,
        ai_gateway=request.app.state.ai_gateway,
    )


def _items_for(session: Session, candidates: list[DedupCandidate]) -> list[DuplicateItem]:
    leads = {
        str(row.id): row
        for row in session.execute(
            select(Lead).where(Lead.id.in_([c.candidate_lead_id for c in candidates]))
        ).scalars()
    } if candidates else {}
    return [
        DuplicateItem(**candidate_to_item(candidate, leads.get(str(candidate.candidate_lead_id))))
        for candidate in candidates
    ]


@router.post("/leads", response_model=LeadCreateResponse, status_code=201)
def create_lead_endpoint(
    payload: LeadCreate,
    background: BackgroundTasks,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    """CRM event stub: store the lead, then reuse the lead.created event."""
    lead = create_lead(session, settings=settings, payload=payload, actor=actor)
    outcome = request.app.state.event_bus.publish(
        LEAD_CREATED,
        {
            "session": session,
            "settings": settings,
            "lead": lead,
            "actor": actor,
            "ai_gateway": request.app.state.ai_gateway,
        },
    )[0]
    session.commit()
    if outcome.task is not None:
        _schedule_drain(background, request)
    return LeadCreateResponse(
        lead_id=lead.id,
        org_id=lead.org_id,
        site_id=lead.site_id,
        customer_status=lead.customer_status,
        dedup=DedupScanResponse(
            lead_id=lead.id,
            run_id=outcome.run.id,
            status=outcome.status,
            candidate_count=len(outcome.candidates),
            ai_needed_count=outcome.run.ai_needed_count,
            task_id=outcome.task.id if outcome.task is not None else None,
            items=_items_for(session, outcome.candidates),
        ),
    )


@router.post("/leads/{lead_id}/dedup", response_model=DedupScanResponse)
def run_dedup_endpoint(
    lead_id: UUID,
    background: BackgroundTasks,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    """Recall now; queue the AI pass when a needs_ai candidate exists."""
    lead = _lead_or_404(session, lead_id, settings)
    outcome = scan_lead(
        session,
        settings=settings,
        lead=lead,
        trigger="manual",
        actor=actor,
        ai_gateway=request.app.state.ai_gateway,
    )
    session.commit()
    if outcome.task is not None:
        _schedule_drain(background, request)
    return DedupScanResponse(
        lead_id=lead.id,
        run_id=outcome.run.id,
        status=outcome.status,
        candidate_count=len(outcome.candidates),
        ai_needed_count=outcome.run.ai_needed_count,
        task_id=outcome.task.id if outcome.task is not None else None,
        items=_items_for(session, outcome.candidates),
    )


@router.get("/leads/{lead_id}/duplicates", response_model=DuplicatesResponse)
def list_duplicates_endpoint(
    lead_id: UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    lead = _lead_or_404(session, lead_id, settings)
    result = list_duplicates(session, settings=settings, lead=lead)
    items = [DuplicateItem(**item) for item in result["items"]]
    return DuplicatesResponse(
        lead_id=result["lead_id"], total=result["total"], counts=result["counts"], items=items
    )


@router.post("/leads/{lead_id}/duplicates/{candidate_id}/resolve", response_model=ResolveResponse)
def resolve_endpoint(
    lead_id: UUID,
    candidate_id: UUID,
    payload: ResolveRequest,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    lead = _lead_or_404(session, lead_id, settings)
    candidate = session.get(DedupCandidate, candidate_id)
    if candidate is None or candidate.deleted_at is not None or candidate.lead_id != lead.id:
        raise NotFoundError("candidate not found")
    try:
        outcome = resolve(
            session,
            settings=settings,
            crm=request.app.state.crm_client,
            lead=lead,
            candidate=candidate,
            action=payload.action,
            actor=actor,
            note=payload.note,
            merge_fields=payload.merge_fields,
        )
    except UpstreamError:
        session.commit()
        raise
    session.commit()
    return ResolveResponse(**outcome)


@router.post("/dedup/review-tasks/{task_id}/decision", response_model=ReviewDecisionResponse)
def decide_review_endpoint(
    task_id: UUID,
    payload: ReviewDecision,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    """L2 gate: only a supervisor may approve the merge of a signed customer."""
    task = session.get(ReviewTask, task_id)
    if task is None or task.deleted_at is not None or task.org_id != settings.org_id:
        raise NotFoundError("review task not found")
    try:
        outcome = decide_review(
            session,
            settings=settings,
            crm=request.app.state.crm_client,
            task=task,
            decision=payload.decision,
            actor=actor,
            note=payload.note,
        )
    except UpstreamError:
        session.commit()
        raise
    session.commit()
    return ReviewDecisionResponse(**outcome)


@router.get("/leads/{lead_id}/dedup/audit", response_model=AuditResponse)
def audit_endpoint(
    lead_id: UUID,
    limit: int = 50,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    lead = _lead_or_404(session, lead_id, settings)
    rows = list(
        session.execute(
            select(AuditLog)
            .where(AuditLog.lead_id == lead.id, AuditLog.deleted_at.is_(None))
            .order_by(AuditLog.created_at.desc())
            .limit(max(1, min(limit, 200)))
        ).scalars()
    )
    items = [
        AuditItem(
            audit_id=row.id,
            actor_id=row.actor_id,
            actor_role=row.actor_role,
            action=row.action,
            candidate_id=row.candidate_id,
            candidate_lead_id=row.candidate_lead_id,
            lead_id=row.lead_id,
            rule_relation=row.rule_relation,
            ai_relation=row.ai_relation,
            ai_confidence=row.ai_confidence,
            review_level=row.review_level,
            detail=row.detail or {},
            created_at=as_aware(row.created_at),
        )
        for row in rows
    ]
    return AuditResponse(lead_id=lead.id, total=len(items), items=items)


@router.get("/dedup/tasks/{task_id}", response_model=TaskStatusResponse)
def task_status_endpoint(
    task_id: UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    task = session.get(DedupTask, task_id)
    if task is None or task.deleted_at is not None or task.org_id != settings.org_id:
        raise NotFoundError("task not found")
    return TaskStatusResponse(
        task_id=task.id,
        status=task.status,
        attempts=task.attempts,
        last_error=task.last_error,
        lead_id=task.lead_id,
        run_id=task.run_id,
    )


@router.post("/dedup/tasks/drain", response_model=DrainResponse)
def drain_endpoint(
    request: Request,
    settings: Settings = Depends(get_settings),
    actor: Actor = Depends(get_actor),
):
    """Operational hook: run pending lead_dedup tasks (also used by the worker)."""
    report = queue_service.drain(
        request.app.state.session_factory,
        settings=settings,
        ai_gateway=request.app.state.ai_gateway,
    )
    return DrainResponse(processed=report.processed, judged=report.judged, failed=report.failed)

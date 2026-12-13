"""``lead_dedup`` task queue: enqueue, drain, retry bookkeeping."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    CANDIDATE_OPEN,
    DedupCandidate,
    DedupRun,
    DedupTask,
    Lead,
    TIER_RANK,
    TIER_UNCERTAIN,
    utcnow,
)

TASK_QUEUED = "queued"
TASK_RUNNING = "running"
TASK_DONE = "done"
TASK_FAILED = "failed"


@dataclass
class DrainReport:
    processed: int = 0
    judged: int = 0
    failed: int = 0


def enqueue_lead_dedup(session: Session, *, lead: Lead, run: DedupRun, settings, actor_id: str) -> DedupTask:
    task = DedupTask(
        org_id=lead.org_id,
        site_id=lead.site_id,
        created_by=actor_id,
        task_type="lead_dedup",
        lead_id=lead.id,
        run_id=run.id,
        status=TASK_QUEUED,
    )
    session.add(task)
    session.flush()
    run.task_id = task.id
    return task


def _apply_verdict(candidate: DedupCandidate, verdict, similarity: float) -> None:
    candidate.ai_relation = verdict.relation
    candidate.ai_confidence = float(verdict.confidence)
    candidate.ai_model = verdict.model
    candidate.ai_status = "judged"
    candidate.name_similarity = similarity
    if verdict.relation in TIER_RANK:
        candidate.tier = verdict.relation
    else:
        candidate.tier = TIER_UNCERTAIN


def process_task(session: Session, task: DedupTask, *, settings, ai_gateway, crm_client=None) -> int:
    """Judge every pending candidate of one run; returns the judged count."""
    task.status = TASK_RUNNING
    task.attempts += 1
    session.flush()
    lead = session.get(Lead, task.lead_id)
    if lead is None:
        task.status = TASK_FAILED
        task.last_error = "lead_missing"
        task.finished_at = utcnow()
        session.flush()
        return 0
    candidates = list(
        session.execute(
            select(DedupCandidate).where(
                DedupCandidate.run_id == task.run_id,
                DedupCandidate.ai_status == "pending",
            )
        ).scalars()
    )
    judged = 0
    for candidate in candidates:
        other = session.get(Lead, candidate.candidate_lead_id)
        if other is None:
            candidate.ai_status = "skipped"
            continue
        verdict = ai_gateway.judge(lead, other, candidate.name_similarity)
        _apply_verdict(candidate, verdict, candidate.name_similarity)
        judged += 1
    task.status = TASK_DONE
    task.finished_at = utcnow()
    session.flush()
    return judged


def drain(session_factory, *, settings, ai_gateway, limit: int = 50) -> DrainReport:
    """Process queued tasks in order. Called after the response is sent."""
    report = DrainReport()
    session: Session = session_factory()
    try:
        tasks = list(
            session.execute(
                select(DedupTask)
                .where(DedupTask.status == TASK_QUEUED)
                .order_by(DedupTask.created_at)
                .limit(limit)
            ).scalars()
        )
        for task in tasks:
            report.processed += 1
            try:
                report.judged += process_task(session, task, settings=settings, ai_gateway=ai_gateway)
                session.commit()
            except Exception as exc:  # keep the queue alive, record the failure
                session.rollback()
                report.failed += 1
                task = session.get(DedupTask, task.id)
                if task is not None:
                    task.status = TASK_QUEUED if task.attempts < settings.task_max_attempts else TASK_FAILED
                    task.last_error = type(exc).__name__ + ": " + str(exc)[:300]
                    session.commit()
    finally:
        session.close()
    return report


__all__ = [
    "DrainReport",
    "TASK_DONE",
    "TASK_FAILED",
    "TASK_QUEUED",
    "TASK_RUNNING",
    "drain",
    "enqueue_lead_dedup",
    "process_task",
]

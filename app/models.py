"""SQLAlchemy models for the lead dedup module.

The CRM core objects (leads) are owned by the S2-CRM work item. This module keeps
a local read-only projection ``sai_lead`` plus its own dedup tables, so the module
can run before the CRM service is wired in. Every business table carries the
platform columns id / org_id / site_id / created_at / created_by / updated_at /
deleted_at (soft delete).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TIER_EXACT = "exact"
TIER_SAME_ENTITY = "same_entity"
TIER_AFFILIATED = "affiliated"
TIER_UNCERTAIN = "uncertain"
TIER_ORDER = (TIER_EXACT, TIER_SAME_ENTITY, TIER_AFFILIATED, TIER_UNCERTAIN)
TIER_RANK = {name: position for position, name in enumerate(TIER_ORDER)}

CANDIDATE_OPEN = "open"
CANDIDATE_DEFERRED = "deferred"
CANDIDATE_PENDING_REVIEW = "pending_review"
CANDIDATE_RESOLVED = "resolved"


def utcnow() -> datetime:
    """Timezone-aware UTC timestamp used as column default."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    site_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Lead(TimestampMixin, Base):
    """Read-only projection of the S2-CRM lead object (subset of fields)."""

    __tablename__ = "sai_lead"

    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    credit_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    contact_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(120), nullable=True)
    website_domain: Mapped[str | None] = mapped_column(String(120), nullable=True)
    address: Mapped[str | None] = mapped_column(String(240), nullable=True)
    parent_group_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    customer_status: Mapped[str] = mapped_column(String(20), nullable=False, default="prospect")
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")


class DedupRun(TimestampMixin, Base):
    """One recall execution for one lead."""

    __tablename__ = "sai_dedup_run"

    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    trigger: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    candidate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_needed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class DedupCandidate(TimestampMixin, Base):
    """A recalled pair (lead, candidate) with merged rule and AI verdicts."""

    __tablename__ = "sai_dedup_candidate"
    __table_args__ = (
        UniqueConstraint("lead_id", "candidate_lead_id", name="uq_sai_dedup_candidate_pair"),
        Index("ix_sai_dedup_candidate_lead_tier", "lead_id", "tier"),
    )

    run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    candidate_lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    rule_relation: Mapped[str] = mapped_column(String(20), nullable=False)
    rule_hits: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    name_similarity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ai_status: Mapped[str] = mapped_column(String(20), nullable=False, default="not_required")
    ai_relation: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ai_model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    tier: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=CANDIDATE_OPEN)
    deferred_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_action: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class DedupExclusion(TimestampMixin, Base):
    """Pairs marked not-duplicate; the same ordered pair never surfaces again."""

    __tablename__ = "sai_dedup_exclusion"
    __table_args__ = (
        UniqueConstraint("lead_id_a", "lead_id_b", name="uq_sai_dedup_exclusion_pair"),
        Index("ix_sai_dedup_exclusion_pair", "lead_id_a", "lead_id_b"),
    )

    lead_id_a: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    lead_id_b: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="dedup_resolve")


class DedupTask(TimestampMixin, Base):
    """Queued ``lead_dedup`` job (AI judging pass for one recall run)."""

    __tablename__ = "sai_dedup_task"

    task_type: Mapped[str] = mapped_column(String(40), nullable=False, default="lead_dedup")
    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReviewTask(TimestampMixin, Base):
    """L2 manual review item (merge against a signed customer)."""

    __tablename__ = "sai_dedup_review_task"

    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    candidate_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    level: Mapped[str] = mapped_column(String(8), nullable=False, default="L2")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_action: Mapped[str] = mapped_column(String(20), nullable=False, default="merge")
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MergeRequest(TimestampMixin, Base):
    """Outbound CRM merge request (the module never writes CRM fields itself)."""

    __tablename__ = "sai_merge_request"

    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    candidate_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    review_level: Mapped[str] = mapped_column(String(8), nullable=False, default="L1")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="submitted")
    crm_request_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class LeadRelation(TimestampMixin, Base):
    """Affiliated-subject relation created by the ``link`` action."""

    __tablename__ = "sai_lead_relation"
    __table_args__ = (
        UniqueConstraint("lead_id", "related_lead_id", name="uq_sai_lead_relation_pair"),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    related_lead_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(20), nullable=False, default="affiliated")
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="dedup_resolve")


class AuditLog(TimestampMixin, Base):
    """Local audit trail; forwarded to the S2-AUDIT service by its own worker."""

    __tablename__ = "sai_audit_log"

    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    candidate_lead_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    rule_relation: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ai_relation: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_level: Mapped[str | None] = mapped_column(String(8), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

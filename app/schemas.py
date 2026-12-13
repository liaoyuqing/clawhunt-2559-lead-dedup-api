"""Request and response models (pydantic v2)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LeadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_name: str = Field(min_length=1, max_length=200)
    credit_code: str | None = Field(default=None, max_length=32)
    contact_phone: str | None = Field(default=None, max_length=40)
    contact_email: str | None = Field(default=None, max_length=120)
    website_domain: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=240)
    parent_group_id: str | None = Field(default=None, max_length=64)
    customer_status: Literal["prospect", "signed"] = "prospect"
    owner_id: str | None = Field(default=None, max_length=64)
    source: str = Field(default="manual", max_length=40)


class DuplicateItem(BaseModel):
    candidate_id: UUID
    candidate_lead_id: UUID
    company_name: str
    credit_code: str | None = None
    customer_status: str
    tier: Literal["exact", "same_entity", "affiliated", "uncertain"]
    rule_relation: str
    rule_hits: list[str]
    name_similarity: float
    ai_status: str
    ai_relation: str | None = None
    ai_confidence: float | None = None
    ai_model: str | None = None
    status: str
    deferred_until: datetime | None = None


class DedupScanResponse(BaseModel):
    lead_id: UUID
    run_id: UUID
    status: Literal["no_duplicates", "queued", "completed"]
    candidate_count: int
    ai_needed_count: int
    task_id: UUID | None = None
    items: list[DuplicateItem] = Field(default_factory=list)


class DuplicatesResponse(BaseModel):
    lead_id: UUID
    total: int
    counts: dict[str, int]
    items: list[DuplicateItem]


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["merge", "link", "not_duplicate", "later"]
    note: str | None = Field(default=None, max_length=240)
    merge_fields: dict[str, str] | None = None


class ResolveResponse(BaseModel):
    lead_id: UUID
    candidate_id: UUID
    action: str
    status: Literal["resolved", "deferred", "pending_review"]
    review_level: Literal["L1", "L2"] | None = None
    crm_request_id: str | None = None
    review_task_id: UUID | None = None
    deferred_until: datetime | None = None
    audit_id: UUID


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=240)


class ReviewDecisionResponse(BaseModel):
    review_task_id: UUID
    status: Literal["approved", "rejected"]
    lead_id: UUID
    candidate_id: UUID
    candidate_status: str
    crm_request_id: str | None = None
    audit_id: UUID


class AuditItem(BaseModel):
    audit_id: UUID
    actor_id: str
    actor_role: str
    action: str
    candidate_id: UUID | None = None
    candidate_lead_id: UUID | None = None
    lead_id: UUID | None = None
    rule_relation: str | None = None
    ai_relation: str | None = None
    ai_confidence: float | None = None
    review_level: str | None = None
    detail: dict = Field(default_factory=dict)
    created_at: datetime


class AuditResponse(BaseModel):
    lead_id: UUID
    total: int
    items: list[AuditItem]


class TaskStatusResponse(BaseModel):
    task_id: UUID
    status: str
    attempts: int
    last_error: str | None = None
    lead_id: UUID
    run_id: UUID | None = None


class DrainResponse(BaseModel):
    processed: int
    judged: int
    failed: int


class LeadCreateResponse(BaseModel):
    lead_id: UUID
    org_id: str
    site_id: str
    customer_status: str
    dedup: DedupScanResponse

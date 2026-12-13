"""dedup core tables

Revision ID: 0002_dedup_core
Revises: 0001_lead_projection
Create Date: 2026-12-08

Adds the recall runs, candidate pairs, the not-duplicate exclusion table, the
lead_dedup task queue, the L2 review queue, the CRM merge request outbox, the
affiliation relations and the local audit trail.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_dedup_core"
down_revision = "0001_lead_projection"
branch_labels = None
depends_on = None


def _platform_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("site_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "sai_dedup_run",
        *_platform_columns(),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("trigger", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("ai_needed_count", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
)
    op.create_index("ix_sai_dedup_run_lead_id", "sai_dedup_run", ["lead_id"])

    op.create_table(
        "sai_dedup_candidate",
        *_platform_columns(),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_lead_id", sa.Uuid(), nullable=False),
        sa.Column("rule_relation", sa.String(20), nullable=False),
        sa.Column("rule_hits", sa.JSON(), nullable=False),
        sa.Column("name_similarity", sa.Float(), nullable=False),
        sa.Column("ai_status", sa.String(20), nullable=False),
        sa.Column("ai_relation", sa.String(20), nullable=True),
        sa.Column("ai_confidence", sa.Float(), nullable=True),
        sa.Column("ai_model", sa.String(80), nullable=True),
        sa.Column("tier", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("deferred_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_action", sa.String(20), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.String(64), nullable=True),
        sa.Column("review_task_id", sa.Uuid(), nullable=True),
        sa.UniqueConstraint("lead_id", "candidate_lead_id", name="uq_sai_dedup_candidate_pair"),
)
    op.create_index("ix_sai_dedup_candidate_org_id", "sai_dedup_candidate", ["org_id"])
    op.create_index("ix_sai_dedup_candidate_tier", "sai_dedup_candidate", ["tier"])
    op.create_index("ix_sai_dedup_candidate_lead_tier", "sai_dedup_candidate", ["lead_id", "tier"])

    op.create_table(
        "sai_dedup_exclusion",
        *_platform_columns(),
        sa.Column("lead_id_a", sa.Uuid(), nullable=False),
        sa.Column("lead_id_b", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(240), nullable=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.UniqueConstraint("lead_id_a", "lead_id_b", name="uq_sai_dedup_exclusion_pair"),
)
    op.create_index("ix_sai_dedup_exclusion_org_id", "sai_dedup_exclusion", ["org_id"])
    op.create_index("ix_sai_dedup_exclusion_pair", "sai_dedup_exclusion", ["lead_id_a", "lead_id_b"])

    op.create_table(
        "sai_dedup_task",
        *_platform_columns(),
        sa.Column("task_type", sa.String(40), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
)
    op.create_index("ix_sai_dedup_task_lead_id", "sai_dedup_task", ["lead_id"])
    op.create_index("ix_sai_dedup_task_status", "sai_dedup_task", ["status"])

    op.create_table(
        "sai_dedup_review_task",
        *_platform_columns(),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.String(8), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("requested_by", sa.String(64), nullable=False),
        sa.Column("requested_action", sa.String(20), nullable=False),
        sa.Column("decided_by", sa.String(64), nullable=True),
        sa.Column("decision_note", sa.String(240), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
)
    op.create_index("ix_sai_dedup_review_task_lead_id", "sai_dedup_review_task", ["lead_id"])
    op.create_index("ix_sai_dedup_review_task_status", "sai_dedup_review_task", ["status"])

    op.create_table(
        "sai_merge_request",
        *_platform_columns(),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("review_level", sa.String(8), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("crm_request_id", sa.String(80), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by", sa.String(64), nullable=True),
)
    op.create_index("ix_sai_merge_request_lead_id", "sai_merge_request", ["lead_id"])

    op.create_table(
        "sai_lead_relation",
        *_platform_columns(),
        sa.Column("lead_id", sa.Uuid(), nullable=False),
        sa.Column("related_lead_id", sa.Uuid(), nullable=False),
        sa.Column("relation_type", sa.String(20), nullable=False),
        sa.Column("note", sa.String(240), nullable=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.UniqueConstraint("lead_id", "related_lead_id", name="uq_sai_lead_relation_pair"),
)
    op.create_index("ix_sai_lead_relation_lead_id", "sai_lead_relation", ["lead_id"])

    op.create_table(
        "sai_audit_log",
        *_platform_columns(),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("actor_role", sa.String(40), nullable=False),
        sa.Column("action", sa.String(60), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("candidate_lead_id", sa.Uuid(), nullable=True),
        sa.Column("rule_relation", sa.String(20), nullable=True),
        sa.Column("ai_relation", sa.String(20), nullable=True),
        sa.Column("ai_confidence", sa.Float(), nullable=True),
        sa.Column("review_level", sa.String(8), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
)
    op.create_index("ix_sai_audit_log_action", "sai_audit_log", ["action"])


def downgrade() -> None:
    op.drop_index("ix_sai_audit_log_action", table_name="sai_audit_log")
    op.drop_table("sai_audit_log")
    op.drop_index("ix_sai_lead_relation_lead_id", table_name="sai_lead_relation")
    op.drop_table("sai_lead_relation")
    op.drop_index("ix_sai_merge_request_lead_id", table_name="sai_merge_request")
    op.drop_table("sai_merge_request")
    op.drop_index("ix_sai_dedup_review_task_status", table_name="sai_dedup_review_task")
    op.drop_index("ix_sai_dedup_review_task_lead_id", table_name="sai_dedup_review_task")
    op.drop_table("sai_dedup_review_task")
    op.drop_index("ix_sai_dedup_task_status", table_name="sai_dedup_task")
    op.drop_index("ix_sai_dedup_task_lead_id", table_name="sai_dedup_task")
    op.drop_table("sai_dedup_task")
    op.drop_index("ix_sai_dedup_exclusion_pair", table_name="sai_dedup_exclusion")
    op.drop_index("ix_sai_dedup_exclusion_org_id", table_name="sai_dedup_exclusion")
    op.drop_table("sai_dedup_exclusion")
    op.drop_index("ix_sai_dedup_candidate_lead_tier", table_name="sai_dedup_candidate")
    op.drop_index("ix_sai_dedup_candidate_tier", table_name="sai_dedup_candidate")
    op.drop_index("ix_sai_dedup_candidate_org_id", table_name="sai_dedup_candidate")
    op.drop_table("sai_dedup_candidate")
    op.drop_index("ix_sai_dedup_run_lead_id", table_name="sai_dedup_run")
    op.drop_table("sai_dedup_run")

"""lead projection

Revision ID: 0001_lead_projection
Revises:
Create Date: 2026-12-08

The S2-CRM work item owns the lead object. This revision materialises the local
read-only projection so the dedup module runs before CRM is wired in. In the
integrated deployment this table already exists in the CRM schema and only the
next revision runs.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_lead_projection"
down_revision = None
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
        "sai_lead",
        *_platform_columns(),
        sa.Column("company_name", sa.String(200), nullable=False),
        sa.Column("normalized_name", sa.String(200), nullable=False),
        sa.Column("credit_code", sa.String(32), nullable=True),
        sa.Column("contact_phone", sa.String(40), nullable=True),
        sa.Column("contact_email", sa.String(120), nullable=True),
        sa.Column("website_domain", sa.String(120), nullable=True),
        sa.Column("address", sa.String(240), nullable=True),
        sa.Column("parent_group_id", sa.String(64), nullable=True),
        sa.Column("customer_status", sa.String(20), nullable=False),
        sa.Column("owner_id", sa.String(64), nullable=True),
        sa.Column("source", sa.String(40), nullable=False),
)
    op.create_index("ix_sai_lead_org_id", "sai_lead", ["org_id"])
    op.create_index("ix_sai_lead_normalized_name", "sai_lead", ["normalized_name"])
    op.create_index("ix_sai_lead_credit_code", "sai_lead", ["credit_code"])
    op.create_index("ix_sai_lead_parent_group_id", "sai_lead", ["parent_group_id"])


def downgrade() -> None:
    op.drop_index("ix_sai_lead_parent_group_id", table_name="sai_lead")
    op.drop_index("ix_sai_lead_credit_code", table_name="sai_lead")
    op.drop_index("ix_sai_lead_normalized_name", table_name="sai_lead")
    op.drop_index("ix_sai_lead_org_id", table_name="sai_lead")
    op.drop_table("sai_lead")

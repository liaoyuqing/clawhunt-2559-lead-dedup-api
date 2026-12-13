"""Lead intake: normalises the projected CRM payload and stores it."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Lead
from app.services.normalize import (
    normalize_domain,
    normalize_email,
    normalize_name,
    normalize_phone,
)


def create_lead(session: Session, *, settings, payload, actor) -> Lead:
    lead = Lead(
        org_id=settings.org_id,
        site_id=settings.site_id,
        created_by=actor.actor_id,
        company_name=payload.company_name.strip(),
        normalized_name=normalize_name(payload.company_name),
        credit_code=(payload.credit_code or "").strip().upper() or None,
        contact_phone=normalize_phone(payload.contact_phone) or None,
        contact_email=normalize_email(payload.contact_email) or None,
        website_domain=normalize_domain(payload.website_domain) or None,
        address=payload.address,
        parent_group_id=payload.parent_group_id,
        customer_status=payload.customer_status,
        owner_id=payload.owner_id,
        source=payload.source,
    )
    session.add(lead)
    session.flush()
    return lead

"""CRM merge client (S2-CRM dependency point).

The module never writes CRM lead fields. It only submits a merge request; the
CRM service performs the field-level merge and keeps the golden record.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class CrmMergeResult:
    request_id: str
    status: str
    submitted_at: datetime
    raw: dict = field(default_factory=dict)


class StubCrmMergeClient:
    """In-process CRM stand-in: accepts the request and records it."""

    name = "stub"

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def submit_merge(
        self,
        *,
        lead_id,
        candidate_lead_id,
        requested_by: str,
        review_level: str,
        merge_fields: dict | None = None,
    ) -> CrmMergeResult:
        call = {
            "lead_id": str(lead_id),
            "candidate_lead_id": str(candidate_lead_id),
            "requested_by": requested_by,
            "review_level": review_level,
            "merge_fields": merge_fields or {},
        }
        self.calls.append(call)
        return CrmMergeResult(
            request_id="crm-mrg-" + uuid.uuid4().hex[:12],
            status="accepted",
            submitted_at=datetime.now(timezone.utc),
            raw={"accepted": True},
        )


class HttpCrmMergeClient:
    """Calls the CRM internal merge endpoint; token comes from the environment."""

    name = "http"

    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def submit_merge(
        self,
        *,
        lead_id,
        candidate_lead_id,
        requested_by: str,
        review_level: str,
        merge_fields: dict | None = None,
    ) -> CrmMergeResult:
        import httpx

        headers = {"Content-Type": "application/json"}
        token = os.environ.get("SAI_CRM_TOKEN", "")
        if token:
            headers["X-Internal-Token"] = token
        payload = {
            "target_lead_id": str(candidate_lead_id),
            "source_lead_id": str(lead_id),
            "requested_by": requested_by,
            "review_level": review_level,
            "merge_fields": merge_fields or {},
        }
        response = httpx.post(
            self.base_url + "/internal/crm/leads/" + str(candidate_lead_id) + "/merge",
            json=payload,
            headers=headers,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        return CrmMergeResult(
            request_id=str(body["request_id"]),
            status=str(body.get("status", "accepted")),
            submitted_at=datetime.now(timezone.utc),
            raw=body,
        )


def build_crm_client(settings) -> StubCrmMergeClient | HttpCrmMergeClient:
    if settings.crm_mode == "http" and settings.crm_base_url:
        return HttpCrmMergeClient(settings.crm_base_url, settings.crm_timeout_seconds)
    return StubCrmMergeClient()

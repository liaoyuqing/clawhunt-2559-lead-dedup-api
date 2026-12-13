"""Model-gateway client for the relation verdict (S5-GW dependency point).

Production calls the internal model gateway; the default build ships a
deterministic stub so the module and its tests run without the gateway.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from app.models import Lead

STUB_MODEL = "stub-relation-v1"


@dataclass(frozen=True)
class AiVerdict:
    relation: str
    confidence: float
    model: str = STUB_MODEL


class StubAiGateway:
    """Deterministic verdicts derived from the name similarity score."""

    name = "stub"

    def judge(self, lead: Lead, other: Lead, similarity: float) -> AiVerdict:
        if similarity >= 0.92:
            return AiVerdict("same_entity", 0.94)
        if similarity >= 0.84:
            return AiVerdict("same_entity", 0.86)
        if similarity >= 0.76:
            return AiVerdict("affiliated", 0.74)
        return AiVerdict("uncertain", 0.55)


class HttpAiGateway:
    """POSTs to the model gateway; the token comes from the environment only."""

    name = "http"

    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def judge(self, lead: Lead, other: Lead, similarity: float) -> AiVerdict:
        import httpx

        headers = {"Content-Type": "application/json"}
        token = os.environ.get("SAI_AI_GATEWAY_TOKEN", "")
        if token:
            headers["X-Internal-Token"] = token
        payload = {
            "task": "leave_dedup_relation",
            "lead": {"id": str(lead.id), "name": lead.company_name, "credit_code": lead.credit_code},
            "candidate": {"id": str(other.id), "name": other.company_name, "credit_code": other.credit_code},
            "similarity": similarity,
        }
        response = httpx.post(
            self.base_url + "/v1/relation/judge",
            json=payload,
            headers=headers,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        return AiVerdict(
            relation=str(body["relation"]),
            confidence=float(body["confidence"]),
            model=str(body.get("model", "gateway")),
        )


def build_ai_gateway(settings) -> StubAiGateway | HttpAiGateway:
    if settings.ai_mode == "http" and settings.ai_gateway_url:
        return HttpAiGateway(settings.ai_gateway_url, settings.ai_timeout_seconds)
    return StubAiGateway()

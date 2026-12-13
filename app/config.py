"""Runtime configuration. Every setting is read from environment variables only."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(name)
    if not raw:
        return default
    items = tuple(part.strip() for part in raw.split(",") if part.strip())
    return items or default


@dataclass(frozen=True)
class Settings:
    """Immutable settings snapshot; tests build their own instance."""

    database_url: str = "sqlite+pysqlite:///:memory:"
    org_id: str = "org-demo-member-space"
    site_id: str = "site-demo-kunshan"
    crm_mode: str = "stub"
    crm_base_url: str = ""
    crm_timeout_seconds: float = 5.0
    ai_mode: str = "stub"
    ai_gateway_url: str = ""
    ai_timeout_seconds: float = 8.0
    defer_days: int = 7
    fuzzy_threshold: float = 0.72
    level2_roles: tuple[str, ...] = field(default_factory=lambda: ("supervisor",))
    task_max_attempts: int = 3
    service_name: str = "sai-lead-dedup"


def load_settings() -> Settings:
    return Settings(
        database_url=_env("SAI_DATABASE_URL", "sqlite+pysqlite:///:memory:"),
        org_id=_env("SAI_ORG_ID", "org-demo-member-space"),
        site_id=_env("SAI_SITE_ID", "site-demo-kunshan"),
        crm_mode=_env("SAI_CRM_MODE", "stub"),
        crm_base_url=_env("SAI_CRM_BASE_URL", ""),
        crm_timeout_seconds=_env_float("SAI_CRM_TIMEOUT_SECONDS", 5.0),
        ai_mode=_env("SAI_AI_MODE", "stub"),
        ai_gateway_url=_env("SAI_AI_GATEWAY_URL", ""),
        ai_timeout_seconds=_env_float("SAI_AI_TIMEOUT_SECONDS", 8.0),
        defer_days=_env_int("SAI_DEDUP_DEFER_DAYS", 7),
        fuzzy_threshold=_env_float("SAI_DEDUP_FUZZY_THRESHOLD", 0.72),
        level2_roles=_env_list("SAI_DEDUP_LEVEL2_ROLES", ("supervisor",)),
        task_max_attempts=_env_int("SAI_DEDUP_TASK_MAX_ATTEMPTS", 3),
        service_name=_env("SAI_SERVICE_NAME", "sai-lead-dedup"),
    )

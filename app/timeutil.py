"""Timezone helpers: SQLite returns naive datetimes, the domain is UTC aware."""
from __future__ import annotations

from datetime import datetime, timezone


def as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)

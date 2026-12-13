"""Minimal in-process event bus used to consume the CRM ``lead.created`` event."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

LEAD_CREATED = "lead.created"

Handler = Callable[..., Any]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}

    def subscribe(self, topic: str, handler: Handler) -> None:
        self._handlers.setdefault(topic, []).append(handler)

    def handler_count(self, topic: str) -> int:
        return len(self._handlers.get(topic, []))

    def publish(self, topic: str, payload: dict) -> list[Any]:
        results = []
        for handler in list(self._handlers.get(topic, [])):
            results.append(handler(payload))
        return results

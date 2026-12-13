"""Caller identity as delivered by the IAM stub (S2-IAM dependency point)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    actor_id: str
    role: str
    org_id: str

    @property
    def is_supervisor(self) -> bool:
        return self.role in SUPERVISOR_ROLES


SUPERVISOR_ROLES = frozenset({"supervisor", "招商主管"})


def actor_can_review_level2(actor: Actor, settings) -> bool:
    if actor.role in settings.level2_roles:
        return True
    return actor.is_supervisor

"""Audit events. The append-only ``audit_log`` table and its sink arrive with the audit task."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Mapping

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuditEvent:
    """One administrative action. ``details`` must never hold secrets or prompt content."""

    actor: str
    action: str
    target: str
    origin_ip: str
    result: str = "success"
    details: Mapping[str, Any] = field(default_factory=dict)


AuditSink = Callable[[AuditEvent], Awaitable[None]]


async def log_sink(event: AuditEvent) -> None:
    """Default sink: a log line with the actor, the action and the target."""
    logger.info(
        "audit actor=%s action=%s target=%s origin=%s result=%s",
        event.actor,
        event.action,
        event.target,
        event.origin_ip,
        event.result,
    )

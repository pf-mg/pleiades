"""The retry rule of the job queue.

A job that fails with a retryable error is tried again after 10, 30 and 90 seconds. ``attempt`` counts
the failures a job already had, so the failure that finds ``attempt = n`` waits ``RETRY_DELAYS[n]``.
The job runs once and is retried at most three times. The failure after the third retry ends the job
as ``max_retries_exceeded``. An error that is never retried ends the job as ``failed`` at once.

Every path that takes a job away from a worker uses this module: a worker ``error`` message, a lease
that expired (``requeue_expired``) and a worker that went away (``WorkerHub``). The module has no
database or gateway import, so it can be tested alone. ``requeue_sql`` builds the one ``UPDATE`` that
the Postgres paths share, from the same constants.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

RETRY_DELAYS: tuple[int, ...] = (10, 30, 90)
MAX_RETRIES = len(RETRY_DELAYS)

# Codes the server itself raises when the worker cannot report an error.
WORKER_LOST = "worker_lost"
LEASE_EXPIRED = "lease_expired"

# The model spilled out of GPU memory on the reporting worker: retryable, on another worker.
MODEL_OFFLOADED = "model_offloaded"
# Codes after which the worker that reported the error does not get the same job again.
EXCLUDING_ERRORS: frozenset[str] = frozenset({MODEL_OFFLOADED})

RETRYABLE_ERRORS: frozenset[str] = frozenset(
    {"runtime_unavailable", WORKER_LOST, LEASE_EXPIRED, "timeout", MODEL_OFFLOADED}
)
NON_RETRYABLE_ERRORS: frozenset[str] = frozenset(
    {"invalid_request", "model_not_found", "context_length_exceeded", "content_policy"}
)

STATE_QUEUED = "queued"
STATE_FAILED = "failed"
STATE_EXCEEDED = "max_retries_exceeded"


def is_retryable(error_code: str, worker_says_retryable: bool = False) -> bool:
    """The server lists decide. A code in neither list follows what the worker reported."""
    if error_code in NON_RETRYABLE_ERRORS:
        return False
    if error_code in RETRYABLE_ERRORS:
        return True
    return bool(worker_says_retryable)


@dataclass(frozen=True)
class RetryDecision:
    state: str
    attempt: int
    delay_seconds: Optional[int] = None
    not_before: Optional[datetime] = None


def decide(attempt: int, error_code: str, now: datetime, worker_says_retryable: bool = False) -> RetryDecision:
    """What happens to a job that failed with ``error_code`` after ``attempt`` earlier failures."""
    if not is_retryable(error_code, worker_says_retryable):
        return RetryDecision(STATE_FAILED, attempt)
    if attempt >= MAX_RETRIES:
        return RetryDecision(STATE_EXCEEDED, attempt + 1)
    delay = RETRY_DELAYS[attempt]
    return RetryDecision(STATE_QUEUED, attempt + 1, delay, now + timedelta(seconds=delay))


def requeue_sql(where: str) -> str:
    """``UPDATE ... RETURNING id`` that applies ``decide`` to the retryable failure of every row in ``where``.

    ``where`` is a trusted SQL condition built by the caller, never user input. The statement takes
    the bind parameters ``now`` and ``code`` plus the ones used in ``where``.
    """
    delay = "CASE attempt " + " ".join(f"WHEN {i} THEN {d}" for i, d in enumerate(RETRY_DELAYS)) + " END"
    exceeded = f"attempt >= {MAX_RETRIES}"
    return (
        'UPDATE "pleiades"."jobs" SET '
        f"state = CASE WHEN {exceeded} THEN '{STATE_EXCEEDED}' ELSE '{STATE_QUEUED}' END, "
        "attempt = attempt + 1, "
        f"not_before = CASE WHEN {exceeded} THEN not_before ELSE CAST(:now AS timestamptz) + ({delay}) * interval '1 second' END, "
        f"finished_at = CASE WHEN {exceeded} THEN CAST(:now AS timestamptz) ELSE NULL END, "
        "error_code = :code, "
        "excluded_workers = CASE WHEN CAST(:code AS text) = ANY(ARRAY["
        + ", ".join(f"'{c}'" for c in sorted(EXCLUDING_ERRORS))
        + "]) AND worker_id IS NOT NULL AND NOT (worker_id = ANY(excluded_workers)) "
        "THEN array_append(excluded_workers, worker_id) ELSE excluded_workers END, "
        f"worker_id = CASE WHEN {exceeded} THEN worker_id ELSE NULL END, "
        "lease_expires_at = NULL "
        f"WHERE {where} RETURNING id, state"
    )


__all__ = [
    "EXCLUDING_ERRORS",
    "LEASE_EXPIRED",
    "MAX_RETRIES",
    "MODEL_OFFLOADED",
    "NON_RETRYABLE_ERRORS",
    "RETRYABLE_ERRORS",
    "RETRY_DELAYS",
    "RetryDecision",
    "WORKER_LOST",
    "decide",
    "is_retryable",
    "requeue_sql",
]

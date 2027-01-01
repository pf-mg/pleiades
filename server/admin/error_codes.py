"""Language-neutral Error_Codes that the routes of worker-model-push-and-panel can return.

The Panel shows each code through ``pleiades.errors.<code>``. A route raises only codes of this tuple, and each
code is a key of ``server.errors.ERROR_TABLE`` (which fixes its HTTP status). The error body is the flat format
of the Rocket clients: ``{"error": "<code>", "message": "<English diagnostic>", "details": {...}}``.
"""

from __future__ import annotations

ERROR_CODES: tuple[str, ...] = (
    "invalid_model_reference",
    "override_required",
    "worker_offline",
    "worker_revoked",
    "runtime_not_supported",
    "agent_too_old",
    "runtime_not_safe",
    "push_in_progress",
    "insufficient_disk",
    "disk_unknown",
    "cloud_model",
    "model_not_allowed",
    "model_not_found",
    "registry_unreachable",
    "invalid_revision",
    "hf_file_ambiguous",
    "hf_hash_unavailable",
    "model_allocated",
    "model_busy",
    "model_source_not_allowed",
    "invalid_request",
    "worker_not_found",
    "operation_not_found",
    "invalid_pause_duration",
    "pause_duration_required",
    "already_paused",
    "pause_set_by_admin",
    "own_worker_paused",
    "worker_paused",
)

__all__ = ["ERROR_CODES"]

"""Worker Prompt Console helpers.

The console key routes live in app.main for v0.1. The legacy application type
``node_console`` is read as equivalent to ``worker_console``; new rows always
store ``worker_console``.
"""

WORKER_CONSOLE_TYPE = "worker_console"
LEGACY_NODE_CONSOLE_TYPE = "node_console"
WORKER_CONSOLE_TYPES = frozenset({WORKER_CONSOLE_TYPE, LEGACY_NODE_CONSOLE_TYPE})


def normalize_application_type(application_type: str | None) -> str | None:
    """Map the legacy ``node_console`` value to ``worker_console`` on read."""
    if application_type == LEGACY_NODE_CONSOLE_TYPE:
        return WORKER_CONSOLE_TYPE
    return application_type


def is_worker_console(application_type: str | None) -> bool:
    return application_type in WORKER_CONSOLE_TYPES

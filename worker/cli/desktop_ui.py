"""v0.2 NiceGUI desktop app placeholder.

The v0.1 Worker is headless. This module marks the v0.2 integration point where
NiceGUI will attach status, models, security, privacy, jobs and Prompt Console
screens to the same FastAPI process and local port.
"""

from .prompt_console import local_model_runtimes


def model_rows(registry) -> list[dict]:
    """Rows for the future models screen: each local model with the runtime that serves it."""
    return [{"model": name, "runtime": runtime} for name, runtime in sorted(local_model_runtimes(registry).items())]

"""Pleiades name in the API documentation (Requirement 4.2).

The gateway app is built with the upstream title and description. They reach the OpenAPI schema
and the API reference page, so they are replaced here, outside the upstream files.
"""

from __future__ import annotations

from typing import Any

API_TITLE = "Pleiades API"
API_DESCRIPTION = (
    "OpenAI-compatible API of the Pleiades gateway. Requests are served by the model workers of the "
    "cluster. The administration panel is at `/ui`."
)


def apply_branding(app: Any) -> None:
    """Set the title and description of ``app`` and drop any schema generated with the old ones."""
    app.title = API_TITLE
    app.description = API_DESCRIPTION
    app.openapi_schema = None
"""Content logging switch and its permanent panel warning (Requirement 16.1, 16.2).

By default the gateway keeps no prompt or response in its spend logs (``store_prompts_in_spend_logs: false``).
``PLEIADES_DEBUG_CONTENT_LOGGING=true`` turns the storage on for debugging. While it is on, either through that
variable or through the gateway's own ``STORE_PROMPTS_IN_SPEND_LOGS`` variable, every HTML page of the panel carries
a fixed warning banner.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Mapping, Optional

TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
GATEWAY_VARIABLE = "STORE_PROMPTS_IN_SPEND_LOGS"
DEBUG_VARIABLE = "PLEIADES_DEBUG_CONTENT_LOGGING"

BANNER = (
    '<div id="pleiades-content-logging-warning" role="alert" style="position:fixed;top:0;left:0;right:0;'
    "z-index:2147483647;padding:6px 12px;background:#b42318;color:#fff;font:600 13px/1.4 sans-serif;"
    'text-align:center">Content logging is ON: prompts and responses are being stored in the spend logs. '
    "Turn off PLEIADES_DEBUG_CONTENT_LOGGING when the debugging is done.</div>"
)


def _is_true(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in TRUE_VALUES


def debug_content_logging(env: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if env is None else env
    return _is_true(env.get(DEBUG_VARIABLE))


def content_logging_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    """Whether the gateway would store prompts, by the Pleiades switch or by the gateway's own variable."""
    env = os.environ if env is None else env
    return debug_content_logging(env) or _is_true(env.get(GATEWAY_VARIABLE))


def apply_content_logging(env: Optional[dict[str, str]] = None) -> bool:
    """Pass the debug switch on to the gateway. Returns whether content logging is on."""
    target = os.environ if env is None else env
    if debug_content_logging(target):
        target[GATEWAY_VARIABLE] = "true"
    return content_logging_enabled(target)


class ContentLoggingBannerMiddleware:
    """Pure ASGI middleware: insert the banner right after ``<body>`` in HTML responses while logging is on."""

    def __init__(self, app: Any, enabled: Callable[[], bool] = content_logging_enabled) -> None:
        self.app = app
        self.enabled = enabled

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or not self.enabled():
            await self.app(scope, receive, send)
            return
        start: dict = {}
        chunks: list[bytes] = []
        passthrough = False

        async def capture(message: dict) -> None:
            nonlocal passthrough
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                if b"text/html" in headers.get(b"content-type", b"") and b"content-encoding" not in headers:
                    start.update(message)
                    return
                passthrough = True
                await send(message)
                return
            if passthrough:
                await send(message)
                return
            chunks.append(message.get("body", b""))
            if message.get("more_body"):
                return
            body = insert_banner(b"".join(chunks))
            headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode("ascii")))
            await send({**start, "headers": headers})
            await send({"type": "http.response.body", "body": body})

        await self.app(scope, receive, capture)


def insert_banner(body: bytes) -> bytes:
    """Put the banner after the opening ``<body ...>`` tag. A page without one is returned as it is."""
    lower = body.lower()
    index = lower.find(b"<body")
    if index < 0:
        return body
    end = lower.find(b">", index)
    if end < 0:
        return body
    return body[: end + 1] + BANNER.encode("utf-8") + body[end + 1 :]


__all__ = [
    "BANNER",
    "ContentLoggingBannerMiddleware",
    "apply_content_logging",
    "content_logging_enabled",
    "debug_content_logging",
    "insert_banner",
]

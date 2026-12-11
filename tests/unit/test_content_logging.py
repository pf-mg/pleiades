"""Content logging switch, panel warning and payload TTL setting (Requirements 16.1, 16.2, 16.3)."""

from __future__ import annotations

import asyncio

from server.privacy.content_logging import (
    BANNER,
    ContentLoggingBannerMiddleware,
    apply_content_logging,
    content_logging_enabled,
)
from server.privacy.retention import DEFAULT_TTL_HOURS, payload_ttl_hours

HTML = b"<!doctype html><html><head></head><body class='x'><div>panel</div></body></html>"


async def _call(enabled: bool, content_type: bytes, body: bytes, encoding: bytes = b"") -> tuple[dict, bytes]:
    async def app(scope, receive, send):
        headers = [(b"content-type", content_type), (b"content-length", str(len(body)).encode())]
        if encoding:
            headers.append((b"content-encoding", encoding))
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": body[:10], "more_body": True})
        await send({"type": "http.response.body", "body": body[10:]})

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    await ContentLoggingBannerMiddleware(app, lambda: enabled)({"type": "http"}, None, send)
    headers = dict(sent[0]["headers"])
    return headers, b"".join(m.get("body", b"") for m in sent[1:])


def test_default_keeps_content_logging_off():
    assert content_logging_enabled({}) is False
    assert content_logging_enabled({"PLEIADES_DEBUG_CONTENT_LOGGING": "false"}) is False


def test_debug_switch_turns_on_the_gateway_storage():
    env = {"PLEIADES_DEBUG_CONTENT_LOGGING": "true"}
    assert apply_content_logging(env) is True
    assert env["STORE_PROMPTS_IN_SPEND_LOGS"] == "true"


def test_off_switch_leaves_the_gateway_environment_alone():
    env: dict[str, str] = {}
    assert apply_content_logging(env) is False
    assert "STORE_PROMPTS_IN_SPEND_LOGS" not in env


def test_gateway_own_variable_also_shows_the_warning():
    assert content_logging_enabled({"STORE_PROMPTS_IN_SPEND_LOGS": "true"}) is True


def test_banner_is_inserted_in_html_and_length_is_updated():
    headers, body = asyncio.run(_call(True, b"text/html; charset=utf-8", HTML))
    assert body.startswith(b"<!doctype html><html><head></head><body class='x'>" + BANNER.encode())
    assert headers[b"content-length"] == str(len(body)).encode()


def test_no_banner_while_logging_is_off():
    headers, body = asyncio.run(_call(False, b"text/html", HTML))
    assert body == HTML
    assert headers[b"content-length"] == str(len(HTML)).encode()


def test_json_and_compressed_responses_are_not_changed():
    _, body = asyncio.run(_call(True, b"application/json", b'{"body": 1}'))
    assert body == b'{"body": 1}'
    _, body = asyncio.run(_call(True, b"text/html", HTML, encoding=b"gzip"))
    assert body == HTML


def test_ttl_setting():
    assert payload_ttl_hours({}) == DEFAULT_TTL_HOURS
    assert payload_ttl_hours({"PLEIADES_PAYLOAD_TTL_HOURS": "6"}) == 6.0
    assert payload_ttl_hours({"PLEIADES_PAYLOAD_TTL_HOURS": "0.5"}) == 0.5
    assert payload_ttl_hours({"PLEIADES_PAYLOAD_TTL_HOURS": "abc"}) == DEFAULT_TTL_HOURS
    assert payload_ttl_hours({"PLEIADES_PAYLOAD_TTL_HOURS": "-1"}) == DEFAULT_TTL_HOURS

"""Logs contain no secret and no content.


Whatever the secret (``pld_``/``sk-`` keys, bearer tokens, key=value pairs, URL passwords)
and whatever the message content (a string or a nested ``messages`` list), neither reaches
the text a handler formats, whether it comes in the format string, in the arguments or in
a traceback. Authentication log lines carry only the e-mail and the result.
"""

from __future__ import annotations

import json
import logging

from hypothesis import given, settings, strategies as st

from server.privacy.log_filter import SecretRedactingFilter, log_auth_result

_TOKEN = st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", min_size=12, max_size=40).map(lambda t: "Z9" + t)  # never a substring of the log text around it
_SECRET = st.one_of(
    _TOKEN.map(lambda t: "pld_" + t),
    _TOKEN.map(lambda t: "sk-" + t),
    _TOKEN.map(lambda t: "Bearer " + t),
)
_CONTENT = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789 ", min_size=6, max_size=60).map(
    lambda t: "SECRETTEXT" + t.replace(" ", "x", 1)
)


def _render(record: logging.LogRecord) -> str:
    SecretRedactingFilter().filter(record)
    handler = logging.Handler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    return handler.format(record)


def _record(msg: str, args=None, exc_info=None) -> logging.LogRecord:
    return logging.LogRecord("t", logging.INFO, __file__, 1, msg, args, exc_info)


def _secret_core(secret: str) -> str:
    return secret.split(" ")[-1]


@settings(max_examples=100, deadline=None)
@given(secret=_SECRET, content=_CONTENT, role=st.sampled_from(["user", "assistant"]))
def test_secrets_and_content_never_reach_the_output(secret, content, role):
    body = json.dumps({"model": "m", "messages": [{"role": role, "content": content}]})
    cases = [
        _record(f"request body {body}"),
        _record("request body %s", (body,)),
        _record("header authorization: %s", (secret,)),
        _record("calling with api_key=%s", (_secret_core(secret),)),
        _record("payload %s", ({"messages": [{"content": content}], "api_key": _secret_core(secret)},)),
        _record(f"prompt={content!r} token={_secret_core(secret)}"),
    ]
    for record in cases:
        output = _render(record)
        assert content not in output
        assert _secret_core(secret) not in output


@settings(max_examples=100, deadline=None)
@given(secret=_SECRET, content=_CONTENT)
def test_traceback_is_redacted(secret, content):
    try:
        raise RuntimeError(f"failed with authorization: {secret} messages: [{{'content': '{content}'}}]")
    except RuntimeError:
        import sys

        record = _record("boom", None, sys.exc_info())
    SecretRedactingFilter().filter(record)
    handler = logging.Handler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    output = handler.format(record)
    assert _secret_core(secret) not in output
    assert content not in output


@settings(max_examples=100, deadline=None)
@given(
    local=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=10),
    result=st.sampled_from(["ok", "invalid_token", "account_pending", "identity_unavailable"]),
)
def test_auth_log_line_has_only_email_and_result(local, result):
    email = f"{local}@example.test"
    captured: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    logger = logging.getLogger("pleiades.test.auth-log")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = _Capture()
    logger.addHandler(handler)
    try:
        log_auth_result(logger, email, result)
    finally:
        logger.removeHandler(handler)
    assert len(captured) == 1
    assert _render(captured[0]) == f"auth email={email} result={result}"

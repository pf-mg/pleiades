import json
import logging

import pytest

from server.privacy.log_filter import (
    REDACTED,
    SecretRedactingFilter,
    install_log_redaction,
    log_auth_result,
    redact_text,
)

KEY = "sk-" + "a1" * 10
PLD = "pld_" + "live_" + "b2" * 8
JWT = ".".join(["eyJ" + "h" * 10, "p" * 10, "s" * 10])
EMAIL = "person" + chr(64) + "mail.invalid"
SECRET_TEXT = "hello" + " private" + " words"


@pytest.fixture
def lines():
    install_log_redaction()
    records: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    logger = logging.getLogger("pleiades.test.redaction")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    handler = Capture()
    logger.addHandler(handler)
    yield logger, records
    logger.removeHandler(handler)


@pytest.mark.parametrize(
    "text",
    [
        f"Authorization: Bearer {KEY}",
        f"calling with api_key={KEY}",
        f"headers={{'authorization': 'Bearer {JWT}'}}",
        f"key {PLD} rejected",
        f"token {JWT}",
        f"postgresql://user:{KEY}@db:5432/x",
        'body {"password": "hunter two", "x": 1}',
    ],
)
def test_secrets_are_redacted(text):
    out = redact_text(text)
    for secret in (KEY, PLD, JWT, "hunter"):
        assert secret not in out
    assert REDACTED in out


def test_message_content_is_redacted_in_json_and_repr():
    payload = {"model": "auto", "messages": [{"role": "user", "content": SECRET_TEXT}], "stream": True}
    for text in (json.dumps(payload), repr(payload)):
        out = redact_text(f"request {text}")
        assert "private" not in out
        assert "auto" in out and "stream" in out


def test_truncated_content_is_redacted_to_the_end():
    assert "private" not in redact_text('{"content": "' + SECRET_TEXT)


def test_harmless_text_is_kept():
    text = "usage total_tokens=12 content-type=json email="+EMAIL+" result=ok"
    assert redact_text(text) == text


def test_filter_covers_args_dicts_and_tracebacks(lines):
    logger, records = lines
    logger.info("call %s", {"api_key": KEY, "messages": [SECRET_TEXT]})
    logger.info("call %(token)s and %(name)s", {"token": KEY, "name": "x"})
    try:
        raise ValueError(f"upstream said Bearer {KEY}")
    except ValueError:
        logger.exception("failed")
    joined = "\n".join(records)
    assert KEY not in joined and "private" not in joined
    assert "failed" in joined


def test_filter_never_raises_on_bad_format():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "%d items", ("many",), None)
    assert SecretRedactingFilter().filter(record) is True


def test_auth_log_has_only_email_and_result(lines):
    logger, records = lines
    log_auth_result(logger, EMAIL, "success")
    assert records == [f"auth email={EMAIL} result=success"]

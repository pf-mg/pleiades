"""Log redaction: no key, token or prompt content reaches a log line.

``SecretRedactingFilter`` rewrites a log record before any handler formats it.
``install_log_redaction`` also wraps the log record factory, so the records of every
logger are covered, the Pleiades ones and the gateway ones (``LiteLLM``, ``uvicorn``,
and so on), whichever handlers they use.

What is redacted:

* secret values: ``Bearer`` credentials, ``sk-`` and ``pld_`` keys, JWTs, the password in
  a connection URL, and the value of keys such as ``api_key``, ``authorization``,
  ``token``, ``secret`` and ``password``;
* content: the value of ``messages``, ``content``, ``prompt``, ``file_text`` and the
  ``raw_*`` payload keys, whether it is a string or a nested list or object.

Authentication logs carry only the e-mail and the result (see ``log_auth_result``).
"""

from __future__ import annotations

import logging
import re
import traceback
from typing import Any

REDACTED = "[REDACTED]"

_SECRET_KEY = (
    r"[\w-]*(?:api[_-]?key|authorization|token|secret|password|passwd|credential|cookie)"
)
_CONTENT_KEY = r"(?:messages|content|prompt|file_text|raw_payload|raw_request|raw_response)"
_KEY = re.compile(
    rf"(?<![\w-])(?P<key>{_SECRET_KEY}|{_CONTENT_KEY})(?P<close>[\"']?)(?P<sep>\s*[:=]\s*)",
    re.IGNORECASE,
)
_KEY_ONLY = re.compile(rf"(?:{_SECRET_KEY}|{_CONTENT_KEY})", re.IGNORECASE)

_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bpld_[A-Za-z0-9_-]{8,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"),
    # user:password@host in a connection URL.
    re.compile(r"(?<=://)[^\s/:@]+:[^\s/@]+(?=@)"),
)

_OPENERS = {"[": "]", "{": "}"}


def _skip_string(text: str, start: int) -> int:
    """Index after the quoted string that begins at ``start``, or the end of the text if it is not closed."""
    quote = text[start]
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == quote:
            return index + 1
        index += 1
    return len(text)


def _skip_structure(text: str, start: int) -> int:
    """Index after the balanced list or object that begins at ``start``."""
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char in "\"'":
            index = _skip_string(text, index)
            continue
        if char in _OPENERS:
            depth += 1
        elif char in "]}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return len(text)


_BARE_VALUE = re.compile(r"(?:(?:Bearer|Basic)\s+)?[^\s,;&)\]}]+", re.IGNORECASE)


def _value_end(text: str, start: int) -> int:
    if start >= len(text):
        return start
    char = text[start]
    if char in "\"'":
        return _skip_string(text, start)
    if char in _OPENERS:
        return _skip_structure(text, start)
    match = _BARE_VALUE.match(text, start)
    return match.end() if match else start


def redact_text(text: str) -> str:
    """Replace secrets and message content in free text."""
    if not text:
        return text
    pieces: list[str] = []
    cursor = 0
    while True:
        match = _KEY.search(text, cursor)
        if match is None:
            break
        end = _value_end(text, match.end())
        if end == match.end():  # nothing to redact after the key
            pieces.append(text[cursor : match.end()])
            cursor = match.end()
            continue
        pieces.append(text[cursor : match.end()])
        pieces.append(REDACTED)
        cursor = end
    pieces.append(text[cursor:])
    result = "".join(pieces)
    for pattern in _PATTERNS:
        result = pattern.sub(REDACTED, result)
    return result


def is_sensitive_key(key: Any) -> bool:
    return isinstance(key, str) and _KEY_ONLY.fullmatch(key) is not None


def redact_value(value: Any) -> Any:
    """Redact a structured value: a sensitive key hides its whole value, strings are scrubbed."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: (REDACTED if is_sensitive_key(k) else redact_value(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [redact_value(v) for v in value]
        return items if isinstance(value, (set, frozenset)) else type(value)(items)
    if isinstance(value, BaseException):
        return redact_text(str(value))
    return value


class SecretRedactingFilter(logging.Filter):
    """Rewrite the record so its message, arguments and traceback carry no secret or content."""

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "_pleiades_redacted", False):
            return True
        try:
            if isinstance(record.msg, str):
                args = record.args
                if args:
                    record.args = redact_value(args) if isinstance(args, (tuple, dict)) else args
                try:
                    message = record.getMessage()
                except Exception:  # noqa: BLE001 - a malformed format string must not break logging
                    message = record.msg
                record.msg = redact_text(message)
                record.args = None
            else:
                record.msg = redact_text(str(redact_value(record.msg)))
                record.args = None
            if record.exc_info and not record.exc_text:
                record.exc_text = redact_text("".join(traceback.format_exception(*record.exc_info)).rstrip("\n"))
            elif record.exc_text:
                record.exc_text = redact_text(record.exc_text)
            if record.stack_info:
                record.stack_info = redact_text(record.stack_info)
        except Exception:  # noqa: BLE001 - never let the filter raise; hide the message instead
            record.msg, record.args = "[log message withheld]", None
        record._pleiades_redacted = True  # type: ignore[attr-defined]
        return True


_FILTER = SecretRedactingFilter()
_FACTORY_MARK = "_pleiades_redacting_factory"

# Gateway and server loggers that keep their own handlers.
GATEWAY_LOGGERS = ("LiteLLM", "LiteLLM Proxy", "LiteLLM Router", "uvicorn", "uvicorn.error", "uvicorn.access")


def install_log_redaction() -> None:
    """Redact every log record of the process. Safe to call more than once."""
    previous = logging.getLogRecordFactory()
    if not getattr(previous, _FACTORY_MARK, False):

        def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
            record = previous(*args, **kwargs)
            _FILTER.filter(record)
            return record

        setattr(factory, _FACTORY_MARK, True)
        logging.setLogRecordFactory(factory)
    # Handlers too, for records built before the factory was installed.
    for logger in (logging.getLogger(), *(logging.getLogger(name) for name in GATEWAY_LOGGERS)):
        for handler in logger.handlers:
            if _FILTER not in handler.filters:
                handler.addFilter(_FILTER)


def log_auth_result(logger: logging.Logger, email: str, result: str) -> None:
    """The only shape of an authentication log line: the e-mail and the result."""
    logger.info("auth email=%s result=%s", email or "-", result)

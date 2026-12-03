REDACTED = "REDACTED"


def redact_if_disabled(value: str | None, enabled: bool) -> str:
    if enabled and value is not None:
        return value
    return REDACTED


def sanitize_error(error: Exception | str) -> str:
    text = str(error)
    if "Bearer " in text or "pld_live_" in text:
        return "sanitized_error"
    return text[:500] or "sanitized_error"

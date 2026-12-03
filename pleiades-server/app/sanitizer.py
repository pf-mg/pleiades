REDACTED = "REDACTED"

SENSITIVE_KEYS = {
    "prompt",
    "response",
    "file_text",
    "raw_payload",
    "raw_request",
    "raw_response",
    "api_key",
    "authorization",
    "token",
    "secret",
}


def redact_if_disabled(value: str | None, enabled: bool) -> str:
    if enabled and value is not None:
        return value
    return REDACTED


def sanitize_error(error: Exception | str) -> str:
    text = str(error)
    for marker in ("Bearer ", "pld_live_", "demo-node-token", "demo-worker-token", "demo-admin-key"):
        if marker in text:
            return "sanitized_error"
    return text[:500] or "sanitized_error"


def redact_mapping(payload: dict, enabled: bool = False) -> dict:
    cleaned = {}
    for key, value in payload.items():
        if key.lower() in SENSITIVE_KEYS:
            cleaned[key] = redact_if_disabled(str(value) if value is not None else None, enabled)
        else:
            cleaned[key] = value
    return cleaned

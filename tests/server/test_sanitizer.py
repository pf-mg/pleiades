from server.privacy.sanitizer import REDACTED, redact_if_disabled, sanitize_error


def test_redacted_layers():
    assert redact_if_disabled("secret", False) == REDACTED
    assert redact_if_disabled("secret", True) == "secret"
    assert redact_if_disabled(None, True) == REDACTED


def test_sanitize_error_masks_secrets():
    assert sanitize_error("Authorization: Bearer pld_live_X") == "sanitized_error"

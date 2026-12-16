"""Expiry warnings.

`certificate_status` warns exactly when 30 days or fewer remain, the daily logger helper allows at most one
line per calendar day, and the CA_Tool warns for the Platform_CA exactly when 180 days or fewer remain.

"""

from __future__ import annotations

import datetime as dt
import importlib.util
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from hypothesis import given, settings, strategies as st

from server import tls

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "platform-ca.py"
_spec = importlib.util.spec_from_file_location("platform_ca", _PATH)
platform_ca = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(platform_ca)

UTC = dt.timezone.utc
_NOW = dt.datetime(2030, 6, 15, 12, 0, tzinfo=UTC)
_KEY = ec.generate_private_key(ec.SECP256R1())


def _cert(remaining: dt.timedelta) -> x509.Certificate:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "expiry.test")])
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(_KEY.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_NOW - dt.timedelta(days=1000))
        .not_valid_after(_NOW + remaining)
        .sign(_KEY, hashes.SHA256())
    )


# Remaining time in hours, spanning past expiry up to well beyond both thresholds, dense around 30 and 180 days.
_hours = st.one_of(
    st.integers(-24 * 400, 24 * 400),
    st.sampled_from([30, 180]).flatmap(lambda d: st.integers(24 * d - 30, 24 * d + 30)),
)


@settings(max_examples=100, deadline=None)
@given(hours=_hours)
def test_certificate_status_warns_exactly_within_30_days(hours):
    cert = _cert(dt.timedelta(hours=hours))
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "cert.pem"
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        status = tls.certificate_status(path, _NOW)
    expected_days = (cert.not_valid_after_utc - _NOW).days
    assert status.days_left == expected_days
    assert status.warn == (expected_days <= 30)


@settings(max_examples=100, deadline=None)
@given(hours=_hours)
def test_ca_tool_warns_exactly_within_180_days(hours):
    cert = _cert(dt.timedelta(hours=hours))
    left = platform_ca.days_left(cert, _NOW)
    message = platform_ca._ca_warning(cert, _NOW)
    assert (message is not None) == (left <= 180)
    if message is not None:
        assert str(left) in message


_events = st.lists(st.integers(0, 24 * 60 * 5), min_size=1, max_size=40).map(sorted)


@settings(max_examples=100, deadline=None)
@given(events=_events, warn=st.booleans())
def test_daily_logger_writes_at_most_one_line_per_day(events, warn):
    status = tls.CertStatus(expires_at=_NOW, days_left=10 if warn else 90, warn=warn)
    start = dt.datetime(2030, 1, 1, tzinfo=UTC)
    last = None
    logged_days = []
    for minutes in events:
        now = start + dt.timedelta(minutes=minutes)
        if tls.should_log_expiry_warning(last, now, status):
            logged_days.append(now.date())
            last = now.date()
    assert len(logged_days) == len(set(logged_days))
    if warn:
        # Every day with at least one check gets exactly one line.
        assert set(logged_days) == {(start + dt.timedelta(minutes=m)).date() for m in events}
    else:
        assert logged_days == []

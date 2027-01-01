"""Property 27: Redaction.

For any text that contains a Worker_Token or a registration code, the redacted ``doctor`` output holds neither secret.
Keys, e-mail addresses and the host names of remote servers do not survive either; loopback hosts stay readable.

**Validates: Requirements 11.5**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.doctor import redact

_ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
# "Z9" start: never a substring of the fixed text around the secret.
_BODY = st.text(alphabet=_ALNUM + "_-", min_size=12, max_size=40).map(lambda t: "Z9" + t)
_TOKEN = _BODY.map(lambda t: "pld_wk_" + t)
_CODE = _BODY.map(lambda t: "pld_rc_" + t)
_KEY = st.one_of(_BODY.map(lambda t: "sk-" + t), _BODY.map(lambda t: "pld_" + "k" + "_" + t))
_LABEL = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=3, max_size=10).map(lambda t: "q" + t)
_EMAIL = st.builds(
    lambda user, domain, tld: f"{user}Z9@{domain}.{tld}",
    _LABEL,
    _LABEL,
    st.sampled_from(["com", "org", "net", "io"]),
)
_PRIVATE_IP = st.one_of(
    st.tuples(st.just(10), st.integers(0, 255), st.integers(0, 255), st.integers(1, 254)),
    st.tuples(st.just(192), st.just(168), st.integers(0, 255), st.integers(1, 254)),
).map(lambda t: ".".join(map(str, t)))
_HOSTNAME = st.builds(lambda a, b: f"{a}z9.{b}.example", _LABEL, _LABEL)
_REMOTE_HOST = st.one_of(_PRIVATE_IP, _HOSTNAME)
_SCHEME = st.sampled_from(["http", "https", "ws", "wss"])
_PORT = st.one_of(st.just(""), st.integers(1, 65535).map(lambda p: f":{p}"))
_LOOPBACK = st.sampled_from(["127.0.0.1", "localhost"])
_FRAME = st.sampled_from(["{}", "value {} end", "[fail] Gateway: {}", "line\n{}\nnext", "x={}", "({})"])


@settings(max_examples=100, deadline=None)
@given(secret=st.one_of(_TOKEN, _CODE, _KEY), frame=_FRAME)
def test_tokens_codes_and_keys_never_survive(secret, frame):
    assert secret not in redact(frame.format(secret))


@settings(max_examples=100, deadline=None)
@given(secret=st.one_of(_TOKEN, _CODE), label=st.sampled_from(["token", "code", "password", "api_key", "Authorization"]), sep=st.sampled_from(["=", ": ", ":"]))
def test_labelled_secrets_never_survive(secret, label, sep):
    assert secret not in redact(f"{label}{sep}{secret}")
    assert secret not in redact(f"Bearer {secret}")


@settings(max_examples=100, deadline=None)
@given(value=_BODY, frame=_FRAME)
def test_literal_extra_values_never_survive(value, frame):
    assert value not in redact(frame.format(value), extra=[value])


@settings(max_examples=100, deadline=None)
@given(email=_EMAIL, frame=_FRAME)
def test_email_addresses_never_survive(email, frame):
    assert email not in redact(frame.format(email))


@settings(max_examples=100, deadline=None)
@given(host=_REMOTE_HOST, scheme=_SCHEME, port=_PORT, frame=_FRAME)
def test_remote_hosts_never_survive_in_urls(host, scheme, port, frame):
    out = redact(frame.format(f"{scheme}://{host}{port}/v1/path"))
    assert host not in out


@settings(max_examples=100, deadline=None)
@given(host=_REMOTE_HOST, frame=_FRAME)
def test_remote_hosts_never_survive_when_listed(host, frame):
    assert host not in redact(frame.format(host), hosts=[host])


@settings(max_examples=100, deadline=None)
@given(host=_REMOTE_HOST, user=_BODY, password=_BODY)
def test_url_credentials_and_host_never_survive(host, user, password):
    out = redact(f"https://{user}:{password}@{host}:8443/x")
    assert host not in out and user not in out and password not in out


@settings(max_examples=50, deadline=None)
@given(host=_LOOPBACK, port=st.integers(1, 65535))
def test_loopback_urls_stay_readable(host, port):
    url = f"http://{host}:{port}/api/tags"
    assert redact(f"runtime {url}") == f"runtime {url}"

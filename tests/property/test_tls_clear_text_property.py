"""Clear text only on loopback.


``clear_text_allowed`` is true exactly for ``localhost``, loopback IPv4 and IPv6 addresses and the given
Docker service names. ``listener_policy`` returns exactly the clear-text listeners when the bind address is
not loopback, and nothing otherwise.
"""

from __future__ import annotations

import ipaddress

from hypothesis import given, settings, strategies as st

from server.tls import clear_text_allowed, listener_policy

_LABEL = st.from_regex(r"[a-z][a-z0-9-]{0,10}[a-z0-9]", fullmatch=True)
_PORT = st.integers(min_value=1, max_value=65535)

_loopback_v4 = st.integers(min_value=0, max_value=2**24 - 1).map(
    lambda n: str(ipaddress.IPv4Address((127 << 24) | n))
)
_loopback_host = st.one_of(
    _loopback_v4,
    st.just("::1"),
    st.sampled_from(["localhost", "LOCALHOST", "LocalHost"]),
)

_remote_v4 = st.ip_addresses(v=4).filter(lambda a: not a.is_loopback).map(str)
_remote_v6 = (
    st.ip_addresses(v=6)
    .filter(lambda a: not a.is_loopback and a.ipv4_mapped is None)
    .map(str)
)
_remote_name = st.builds(lambda a, b: f"{a}.{b}", _LABEL, _LABEL).filter(
    lambda h: h.lower() != "localhost"
)
_remote_host = st.one_of(_remote_v4, _remote_v6, _remote_name)

_service_names = st.lists(_LABEL.filter(lambda n: n.lower() != "localhost"), max_size=5)


def _is_v6(host: str) -> bool:
    return ":" in host


def _forms(host: str, port: int, scheme: str) -> list[str]:
    """Same host written as a bare host, ``host:port`` and a URL."""
    bracketed = f"[{host}]" if _is_v6(host) else host
    forms = [host, f"{scheme}://{bracketed}", f"{scheme}://{bracketed}:{port}/path?q=1"]
    if not _is_v6(host):
        forms.append(f"{host}:{port}")
    return forms


@settings(max_examples=100, deadline=None)
@given(host=_loopback_host, port=_PORT, scheme=st.sampled_from(["http", "https", "ws", "wss"]), services=_service_names)
def test_loopback_is_always_allowed(host, port, scheme, services):
    for form in _forms(host, port, scheme):
        assert clear_text_allowed(form, services), form


@settings(max_examples=100, deadline=None)
@given(host=_remote_host, port=_PORT, scheme=st.sampled_from(["http", "https", "ws", "wss"]), services=_service_names)
def test_remote_host_is_refused_unless_a_service_name(host, port, scheme, services):
    for form in _forms(host, port, scheme):
        assert not clear_text_allowed(form, services), form


@settings(max_examples=100, deadline=None)
@given(
    service=_LABEL.filter(lambda n: n.lower() != "localhost"),
    others=_service_names,
    port=_PORT,
    scheme=st.sampled_from(["http", "ws"]),
    upper=st.booleans(),
)
def test_given_service_names_are_allowed_and_only_those(service, others, port, scheme, upper):
    written = service.upper() if upper else service
    names = [service, *others]
    for form in _forms(written, port, scheme):
        assert clear_text_allowed(form, names), form
        if service.lower() not in {o.lower() for o in others}:
            assert not clear_text_allowed(form, others), form


@settings(max_examples=100, deadline=None)
@given(empty=st.sampled_from(["", "   ", "http://", "http:///path"]), services=_service_names)
def test_empty_host_is_refused(empty, services):
    assert not clear_text_allowed(empty, services)


_MODE = st.sampled_from(["files", "internal", "true", "acme", "FILES", " files ", "off", "false", "", "none", "OFF"])
_SECURE = {"files", "internal", "true", "acme"}
_listener_modes = st.dictionaries(
    st.sampled_from(["client", "worker", "panel", "admin", "extra"]), _MODE, max_size=5
)


@settings(max_examples=100, deadline=None)
@given(bind=_remote_host, modes=_listener_modes)
def test_non_loopback_bind_reports_exactly_the_clear_text_listeners(bind, modes):
    expected = [name for name, mode in modes.items() if mode.strip().lower() not in _SECURE]
    assert listener_policy(bind, modes) == expected


@settings(max_examples=100, deadline=None)
@given(bind=_loopback_host, modes=_listener_modes)
def test_loopback_bind_reports_nothing(bind, modes):
    assert listener_policy(bind, modes) == []

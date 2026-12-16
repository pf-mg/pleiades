"""Bootstrap commands are rendered safely.

`render_bootstrap` refuses an invalid host, port, fingerprint or pin. Otherwise each value appears exactly once as a
quoted literal, the commands download only from that host and port, and no registration code is present.

"""

from __future__ import annotations

import base64
import re

import pytest
from hypothesis import given, settings, strategies as st

from server.workers.install import BootstrapError, render_bootstrap

_label = st.from_regex(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,10}[A-Za-z0-9])?", fullmatch=True)
_dns = st.lists(_label, min_size=1, max_size=4).map(".".join)
_hosts = st.one_of(st.ip_addresses(v=4).map(str), st.ip_addresses(v=6).map(str), _dns)
_ports = st.integers(1, 65535)
_fingerprints = st.from_regex(r"[0-9A-Fa-f]{64}", fullmatch=True)
_pins = st.binary(min_size=32, max_size=32).map(lambda b: base64.b64encode(b).decode("ascii"))

_DANGEROUS = "'\"`$;|&<>(){}\\ \t\r\n%/*?#!"
_bad_chars = st.text(alphabet=_DANGEROUS, min_size=1, max_size=3)
_bad_hosts = st.one_of(
    st.just(""),
    st.tuples(_dns, _bad_chars, st.text(max_size=5)).map(lambda t: t[0] + t[1] + t[2]),
    st.tuples(_bad_chars, _dns).map(lambda t: t[0] + t[1]),
    # IPv6 with a zone id: the standard library accepts any text after "%".
    st.tuples(st.ip_addresses(v=6).map(str), st.text(min_size=1, max_size=8)).map(lambda t: f"{t[0]}%{t[1]}"),
    st.text(max_size=30).filter(lambda s: re.search(r"[^A-Za-z0-9.:-]", s) is not None),
)
_bad_ports = st.one_of(st.integers(max_value=0), st.integers(min_value=65536), st.booleans(), st.text(max_size=3))
_bad_fingerprints = st.one_of(
    st.text(max_size=80),
    _fingerprints.map(lambda s: s[:-1]),
    _fingerprints.map(lambda s: s + "0"),
    _fingerprints.map(lambda s: s[:-1] + "'"),
    _fingerprints.map(lambda s: s + "\n"),
)
_bad_pins = st.one_of(
    st.text(max_size=60),
    st.binary(min_size=0, max_size=64).filter(lambda b: len(b) != 32).map(lambda b: base64.b64encode(b).decode()),
    _pins.map(lambda s: s + "'"),
    _pins.map(lambda s: s + "\n"),
)

_URL = re.compile(r"https?://[^\s'\"|]+")


@settings(max_examples=100, deadline=None)
@given(host=_bad_hosts, port=_ports, fp=_fingerprints, pin=_pins)
def test_invalid_host_is_refused(host, port, fp, pin):
    with pytest.raises(BootstrapError):
        render_bootstrap(host, port, fp, pin)


@settings(max_examples=100, deadline=None)
@given(host=_hosts, port=_bad_ports, fp=_fingerprints, pin=_pins)
def test_invalid_port_is_refused(host, port, fp, pin):
    with pytest.raises(BootstrapError):
        render_bootstrap(host, port, fp, pin)


@settings(max_examples=100, deadline=None)
@given(host=_hosts, port=_ports, fp=_bad_fingerprints, pin=_pins)
def test_invalid_fingerprint_is_refused(host, port, fp, pin):
    with pytest.raises(BootstrapError):
        render_bootstrap(host, port, fp, pin)


@settings(max_examples=100, deadline=None)
@given(host=_hosts, port=_ports, fp=_fingerprints, pin=_bad_pins)
def test_invalid_pin_is_refused(host, port, fp, pin):
    with pytest.raises(BootstrapError):
        render_bootstrap(host, port, fp, pin)


@settings(max_examples=100, deadline=None)
@given(host=_hosts, port=_ports, fp=_fingerprints, pin=_pins)
def test_valid_values_render_once_quoted_and_download_only_from_host(host, port, fp, pin):
    cmds = render_bootstrap(host, port, fp, pin)
    win, lin = cmds["windows"], cmds["linux"]
    assert set(cmds) == {"windows", "linux"}

    # Each value appears once, as a single-quoted literal.
    assert win.count(f"$h='{host}';") == 1
    assert win.count(f"$f='{fp}';") == 1
    assert win.count(f"$p={port};") == 1
    assert win.count(fp) == 1 and lin.count(pin) == 1
    assert lin.count(f"'sha256//{pin}'") == 1
    url_host = f"[{host}]" if ":" in host else host
    assert lin.count(f"'https://{url_host}:{port}/install.sh'") == 1

    # install.sh is bash (it fails on dash), so the pipe must go to bash.
    assert lin.endswith(" | bash")

    # Downloads only from that host and port.
    assert _URL.findall(lin) == [f"https://{url_host}:{port}/install.sh"]
    win_urls = _URL.findall(win)
    assert len(win_urls) == 1
    expected_win_host = "[${h}]" if ":" in host else "${h}"
    assert win_urls[0] == f"https://{expected_win_host}:$p/install.ps1"

    # No registration code.
    for text in (win, lin):
        assert not re.search(r"regist|code|token|secret|password", text, re.IGNORECASE)

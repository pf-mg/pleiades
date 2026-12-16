"""Property: the installer renderer refuses bad values and injects good ones as quoted literals.

`render_installer` refuses a public URL that is not https (http only on loopback), or has userinfo, a path, a query
or a quote; a fingerprint that is not 64 hex digits; and a pin that is not the base64 of 32 bytes. Otherwise each
value replaces its token exactly once, inside the quotes of the script.


Also: for any string offered as the public worker URL, `render_installer` either refuses it or embeds it as one
single-quoted literal that reads back as the validated origin, and the real scripts hold it that way.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from server.tls import _is_loopback
from server.workers.install import INSTALL_DIR, INSTALL_PS1, INSTALL_SH, BootstrapError, render_installer

_label = st.from_regex(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,10}[A-Za-z0-9])?", fullmatch=True)
_dns = st.lists(_label, min_size=1, max_size=4).map(".".join).filter(lambda h: h.lower() != "localhost")
_public_hosts = st.one_of(st.just("example.test"), st.ip_addresses(v=4).filter(lambda a: not a.is_loopback).map(str), _dns)
_loopback = st.one_of(st.just("127.0.0.1"), st.just("[::1]"), st.just("localhost"), st.integers(1, 254).map(lambda n: f"127.0.0.{n}"))
_ports = st.one_of(st.just(""), st.integers(1, 65535).map(lambda p: f":{p}"))
_fingerprints = st.from_regex(r"[0-9A-Fa-f]{64}", fullmatch=True)
_pins = st.binary(min_size=32, max_size=32).map(lambda b: base64.b64encode(b).decode("ascii"))

_SCRIPT = "S='{{WORKER_URL}}'\nF='{{CA_FINGERPRINT}}'\nP='{{SERVER_PIN}}'\n"
_GOOD = ("https://example.test", "a" * 64, base64.b64encode(bytes(32)).decode())

_bad_urls = st.one_of(
    st.just(""),
    st.tuples(_public_hosts, _ports).map(lambda t: f"http://{t[0]}{t[1]}"),  # clear text off loopback
    st.tuples(_public_hosts, _ports).map(lambda t: f"ftp://{t[0]}{t[1]}"),
    st.tuples(_public_hosts, _ports).map(lambda t: f"{t[0]}{t[1]}"),  # no scheme
    st.tuples(_public_hosts, st.sampled_from(["'", '"', "`", "$", ";", " ", "\\", "\n", "@", "/x", "?q=1", "#f", "|", "&"])).map(
        lambda t: f"https://{t[0]}{t[1]}"
    ),
    st.tuples(_public_hosts).map(lambda t: f"https://user:pw@{t[0]}"),
    _public_hosts.map(lambda h: f"https://{h}:0"),
    _public_hosts.map(lambda h: f"https://{h}:65536"),
    st.text(max_size=40),
)
@settings(max_examples=100, deadline=None)
@given(url=_bad_urls)
def test_invalid_url_is_refused(url):
    with pytest.raises(BootstrapError):
        render_installer(_SCRIPT, url, _GOOD[1], _GOOD[2])


@pytest.mark.parametrize("fp", ["", "a" * 63, "a" * 65, "g" * 64, "a" * 63 + "'", "a" * 64 + "\n"])
def test_invalid_fingerprint_is_refused(fp):
    # Same validator as render_bootstrap (property-tested in test_bootstrap_render_property); this checks the wiring.
    with pytest.raises(BootstrapError):
        render_installer(_SCRIPT, _GOOD[0], fp, _GOOD[2])


@pytest.mark.parametrize("pin", ["", "abc", _GOOD[2] + "'", _GOOD[2] + "\n", base64.b64encode(bytes(31)).decode()])
def test_invalid_pin_is_refused(pin):
    with pytest.raises(BootstrapError):
        render_installer(_SCRIPT, _GOOD[0], _GOOD[1], pin)


@settings(max_examples=100, deadline=None)
@given(host=st.one_of(_public_hosts, st.ip_addresses(v=6).map(lambda a: f"[{a}]")), port=_ports, fp=_fingerprints, pin=_pins,
       trailing=st.sampled_from(["", "/"]))
def test_https_values_are_injected_once_inside_quotes(host, port, fp, pin, trailing):
    out = render_installer(_SCRIPT, f"https://{host}{port}{trailing}", fp, pin)
    assert out == f"S='https://{host.lower()}{port}'\nF='{fp.lower()}'\nP='{pin}'\n"
    assert "{{" not in out and "}}" not in out


@settings(max_examples=100, deadline=None)
@given(host=_loopback, port=_ports, fp=_fingerprints, pin=_pins)
def test_loopback_http_is_allowed(host, port, fp, pin):
    out = render_installer(_SCRIPT, f"http://{host}{port}", fp, pin)
    assert out.startswith(f"S='http://{host}{port}'\n")
    assert out.count("{{") == 0


FP = "ab" * 32
PIN = base64.b64encode(bytes(range(32))).decode()
_UNSAFE = set("'\"`$;&|<>()\\ \t\r\n@?#%*!{}^~,=+")
_ORIGIN = re.compile(r"(https|http)://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(:[0-9]{1,5})?")

_script = "PS: [string] $Server = '{{WORKER_URL}}'\nSH: S='{{WORKER_URL}}' F='{{CA_FINGERPRINT}}' P='{{SERVER_PIN}}'\n"

# Mostly-plausible URLs with random hostile pieces, plus fully arbitrary text.
_piece = st.sampled_from(
    ["https://", "http://", "example.test", "127.0.0.1", "localhost", "[::1]", "[2001:db8::1]", ":8443", ":0", ":99999",
     "/", "/x", "?a=b", "#f", "user@", "u:p@", "'", '"', "`", "$(x)", ";", "&", "|", " ", "\n", "\r", "\\", "%41", "é"]
)
_urls = st.one_of(st.lists(_piece, min_size=1, max_size=6).map("".join), st.text(max_size=60))


@settings(max_examples=100, deadline=None)
@given(url=_urls)
def test_any_url_is_refused_or_embedded_safely(url):
    try:
        out = render_installer(_script, url, FP, PIN)
    except BootstrapError:
        return
    lines = out.splitlines()
    assert len(lines) == 2 and lines[0].startswith("PS: [string] $Server = '") and lines[0].endswith("'")
    literal = lines[0][len("PS: [string] $Server = '"):-1]
    # The literal is one value with no quote, newline, whitespace or shell/PowerShell metacharacter.
    assert not (_UNSAFE & set(literal))
    assert _ORIGIN.fullmatch(literal)
    assert lines[1] == f"SH: S='{literal}' F='{FP}' P='{PIN}'"
    scheme, rest = literal.split("://", 1)
    host = rest.rsplit(":", 1)[0] if re.search(r":\d+$", rest) and not rest.endswith("]") else rest
    host = host.strip("[]")
    if scheme == "http":
        assert _is_loopback(host)
    # Read back: the literal equals the input minus an optional single trailing slash and host case.
    assert literal.lower() == url.rstrip("/").lower()


@settings(max_examples=100, deadline=None)
@given(host=st.sampled_from(["example.test", "203.0.113.7", "[2001:db8::1]", "gw.internal"]),
       port=st.sampled_from(["", ":4001", ":443", ":65535"]),
       text=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=30))
def test_only_the_placeholders_change(host, port, text):
    script = text.replace("{{", "") + "A='{{WORKER_URL}}'" + text.replace("{{", "")
    out = render_installer(script, f"https://{host}{port}", FP, PIN)
    assert out == script.replace("{{WORKER_URL}}", f"https://{host}{port}")


@pytest.mark.parametrize("name", [INSTALL_SH, INSTALL_PS1])
@pytest.mark.parametrize("url", ["https://gw.example.test:4001", "http://127.0.0.1:4001"])
def test_real_scripts_hold_the_url_as_single_quoted_literal(name, url):
    text = (Path(INSTALL_DIR) / name).read_text(encoding="utf-8")
    out = render_installer(text, url, FP, PIN)
    assert f"'{url}'" in out
    assert out.count(url) == text.count("{{WORKER_URL}}")
    for m in re.finditer(re.escape(url), out):
        assert out[m.start() - 1] == "'" and out[m.end()] == "'"
    with pytest.raises(BootstrapError):
        render_installer(text, "http://example.test:4001", FP, PIN)

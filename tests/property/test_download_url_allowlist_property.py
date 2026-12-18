"""Property 3: Download URL allowlist.

``allowed_download_url`` is true only for https URLs on github.com, without user info, with port
absent or 443, and a path under /ollama/ollama/releases/download/ (after decoding) with no ``..``
segment. ``allowed_redirect`` is true only for https URLs on one of the three allowed hosts.

**Validates: Requirements 1.5**
"""

from __future__ import annotations

from urllib.parse import unquote, urlsplit

from hypothesis import given, settings, strategies as st

from server.workers.runtime_installers import (
    DOWNLOAD_PATH_PREFIX,
    REDIRECT_HOSTS,
    allowed_download_url,
    allowed_redirect,
)

_SETTINGS = settings(max_examples=200, deadline=None)

_seg = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-", min_size=1, max_size=12).filter(
    lambda s: s not in (".", "..")
)
_tail = st.lists(_seg, min_size=1, max_size=4).map("/".join)
_port = st.sampled_from(["", ":443"])
_bad_port = st.sampled_from([":80", ":8443", ":0", ":444", ":65535"])
_other_host = st.sampled_from(
    [
        "example.com",
        "githubusercontent.com",
        "evil-github.com",
        "github.com.evil.com",
        "api.github.com",
        "gist.github.com",
        "objects.githubusercontent.com.evil.com",
    ]
)
_redirect_host = st.sampled_from(sorted(REDIRECT_HOSTS))
_dotdot = st.sampled_from(["..", "%2e%2e", "%2E%2E", ".%2e", "%2e."])


@_SETTINGS
@given(tail=_tail, port=_port)
def test_download_accepts_canonical_urls(tail: str, port: str) -> None:
    assert allowed_download_url(f"https://github.com{port}{DOWNLOAD_PATH_PREFIX}{tail}")


@_SETTINGS
@given(tail=_tail, port=_port, scheme=st.sampled_from(["http", "ftp", "file", "HTTP", ""]))
def test_download_rejects_non_https(tail: str, port: str, scheme: str) -> None:
    prefix = f"{scheme}://" if scheme else "//"
    assert not allowed_download_url(f"{prefix}github.com{port}{DOWNLOAD_PATH_PREFIX}{tail}")


@_SETTINGS
@given(tail=_tail, host=_other_host)
def test_download_rejects_other_hosts(tail: str, host: str) -> None:
    assert not allowed_download_url(f"https://{host}{DOWNLOAD_PATH_PREFIX}{tail}")


@_SETTINGS
@given(tail=_tail, user=st.sampled_from(["u", "u:p", "github.com", "evil.com", ""]))
def test_download_rejects_user_info(tail: str, user: str) -> None:
    assert not allowed_download_url("https://" + user + "@" + "github.com" + DOWNLOAD_PATH_PREFIX + tail)


@_SETTINGS
@given(tail=_tail, port=_bad_port)
def test_download_rejects_other_ports(tail: str, port: str) -> None:
    assert not allowed_download_url(f"https://github.com{port}{DOWNLOAD_PATH_PREFIX}{tail}")


@_SETTINGS
@given(
    tail=_tail,
    path=st.sampled_from(
        [
            "/ollama/ollama/releases/latest/download/",
            "/ollama/ollama/releases/",
            "/ollama/ollama/",
            "/evil/ollama/releases/download/",
            "/ollama/other/releases/download/",
            "/",
            "",
        ]
    ),
)
def test_download_rejects_wrong_path_prefix(tail: str, path: str) -> None:
    assert not allowed_download_url(f"https://github.com{path}{tail}")


@_SETTINGS
@given(before=st.lists(_seg, max_size=2), after=st.lists(_seg, max_size=2), dd=_dotdot)
def test_download_rejects_dot_dot_segments(before: list[str], after: list[str], dd: str) -> None:
    path = "/".join([*before, dd, *after])
    assert not allowed_download_url(f"https://github.com{DOWNLOAD_PATH_PREFIX}{path}")


@_SETTINGS
@given(url=st.one_of(st.text(max_size=80), st.none(), st.integers(), st.binary(max_size=20)))
def test_arbitrary_input_never_raises_and_accepted_urls_satisfy_rules(url: object) -> None:
    download = allowed_download_url(url)
    redirect = allowed_redirect(url)
    assert isinstance(download, bool) and isinstance(redirect, bool)
    if download:
        parts = urlsplit(url)
        assert parts.scheme == "https" and parts.hostname == "github.com"
        assert "@" not in parts.netloc and parts.port in (None, 443)
        path = unquote(parts.path)
        assert path.startswith(DOWNLOAD_PATH_PREFIX) and ".." not in path.split("/")
        assert redirect
    if redirect:
        parts = urlsplit(url)
        assert parts.scheme == "https" and parts.hostname in REDIRECT_HOSTS


@_SETTINGS
@given(host=_redirect_host, port=_port, path=st.one_of(st.just(""), _tail.map(lambda t: "/" + t)))
def test_redirect_accepts_allowed_hosts(host: str, port: str, path: str) -> None:
    assert allowed_redirect(f"https://{host}{port}{path}")


@_SETTINGS
@given(host=_other_host, path=st.one_of(st.just(""), _tail.map(lambda t: "/" + t)))
def test_redirect_rejects_other_hosts(host: str, path: str) -> None:
    assert not allowed_redirect(f"https://{host}{path}")


@_SETTINGS
@given(
    host=_redirect_host,
    path=_tail,
    variant=st.sampled_from(["http", "user", "port"]),
    port=_bad_port,
)
def test_redirect_rejects_non_https_userinfo_and_ports(host: str, path: str, variant: str, port: str) -> None:
    if variant == "http":
        url = f"http://{host}/{path}"
    elif variant == "user":
        url = "https://" + "u" + "@" + host + "/" + path
    else:
        url = f"https://{host}{port}/{path}"
    assert not allowed_redirect(url)

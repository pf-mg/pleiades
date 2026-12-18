"""Worker listener classification of the Ollama installer routes.

Feature: ollama-installer-distribution, Property 7: Worker listener classification
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.app import route_class

PREFIX = "/runtime-installers/ollama/"
MANIFEST = PREFIX + "manifest.json"

SAFE = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-/", min_size=1, max_size=40)
READ_METHODS = st.sampled_from(["GET", "HEAD", "get", "head"])
OTHER_METHODS = st.sampled_from(["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT", "post"])


@settings(max_examples=100)
@given(method=READ_METHODS, name=SAFE)
def test_read_on_installer_paths_is_worker(method: str, name: str) -> None:
    """**Validates: Requirements 2.1, 2.4**"""
    assert route_class(MANIFEST, method) == "worker"
    assert route_class(PREFIX + name, method) == "worker"


@settings(max_examples=100)
@given(method=OTHER_METHODS, name=SAFE)
def test_other_methods_on_installer_paths_are_admin(method: str, name: str) -> None:
    """**Validates: Requirements 2.1, 2.4**"""
    assert route_class(MANIFEST, method) == "admin"
    assert route_class(PREFIX + name, method) == "admin"


@settings(max_examples=100)
@given(
    method=st.sampled_from(["GET", "HEAD", "POST", "PUT", "DELETE"]),
    path=st.one_of(
        st.just(PREFIX),
        st.just("/runtime-installers/ollama"),
        SAFE.map(lambda s: "/runtime-installers/other/" + s),
        SAFE.map(lambda s: "/runtime-installers/" + s.lstrip("/")).filter(lambda p: not p.startswith(PREFIX)),
        SAFE.map(lambda s: "/x" + PREFIX + s),
        SAFE.map(lambda s: "/runtime-installers/ollama" + s.lstrip("/")).filter(lambda p: not p.startswith(PREFIX)),
    ),
)
def test_other_paths_are_unchanged(method: str, path: str) -> None:
    """**Validates: Requirements 2.1, 2.4**"""
    assert route_class(path, method) == "admin"

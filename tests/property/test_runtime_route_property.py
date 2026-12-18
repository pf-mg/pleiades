"""Only the manifest file is served.

For any requested name (encoded separators, `..`, other tags, empty strings), the installer route answers with file
content only when the name equals the manifest `file`, and answers 404 otherwise and whenever the store is empty.

**Validates: Requirements 2.2, 2.3**
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st

from server.workers.install import RUNTIME_PREFIX, build_router
from server.workers.runtime_installers import Download, RuntimeStore

TAG = "v0.40.22"
FILE = f"OllamaSetup-{TAG}.exe"
CONTENT = b"installer-bytes"

_tmp = tempfile.TemporaryDirectory()
_full_dir = Path(_tmp.name) / "full"
_empty_dir = Path(_tmp.name) / "empty"
_empty_dir.mkdir()


def _client(directory: Path) -> TestClient:
    router = build_router(
        tls_dir=_tmp.name,
        admin_dependency=lambda: "admin",
        env={"PLEIADES_RUNTIME_INSTALLERS_DIR": str(directory)},
    )
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


_full_store = RuntimeStore(_full_dir)
_temp = _full_store.temp_file()
_temp.write_bytes(CONTENT)
_full_store.install(
    _temp,
    Download(tag=TAG, url="https://github.com/ollama/ollama/releases/download/x", size=len(CONTENT),
             sha256=hashlib.sha256(CONTENT).hexdigest()),
)
assert _full_store.manifest() is not None

FULL = _client(_full_dir)
EMPTY = _client(_empty_dir)

_other_tag = st.builds(
    lambda a, b, c: f"OllamaSetup-v{a}.{b}.{c}.exe", st.integers(0, 99), st.integers(0, 99), st.integers(0, 99)
)
_special = st.sampled_from([
    "", ".", "..", "%2e%2e", "..%2f", "%2e%2e%2f", "..%5c", "%2F", "%5C", "%00", "manifest",
    # Literal `x/../` segments are normalised by the HTTP client before the request leaves, so only encoded forms count.
    f"..%2F{FILE}", f"%2e%2e%2f{FILE}", f"/{FILE}", f"{FILE}%00", f"{FILE}.", f"{FILE}%20",
    f"{FILE.lower()}", f"{FILE.upper()}", f"{FILE}%2F..", f"x%2F..%2F{FILE}", f"sub%2F{FILE}", f"..%5C{FILE}",
    "state.json", ".download-x", "OllamaSetup-v0.40.21.exe", "OllamaSetup-.exe",
])
_names = st.one_of(
    _special.map(lambda n: ("raw", n)),
    _other_tag.map(lambda n: ("raw", n)),
    # "manifest.json" is its own route (the manifest, not an installer), so it is not a "name" here.
    st.text(max_size=40).filter(lambda n: n != "manifest.json").map(lambda n: ("text", n)),
)


def _url(item: tuple[str, str]) -> str:
    # `_special` entries are already URL text; free text is quoted so every separator is encoded.
    kind, name = item
    return RUNTIME_PREFIX + (name if kind == "raw" else quote(name, safe=""))


@settings(max_examples=200, deadline=None)
@given(name=_names)
def test_only_manifest_file_is_served(name: tuple[str, str]) -> None:
    for method in ("get", "head"):
        response = getattr(FULL, method)(_url(name))
        if name == ("raw", FILE) or name == ("text", FILE):
            assert response.status_code == 200
        else:
            assert response.status_code == 404, (name, response.status_code)
            assert CONTENT not in response.content


@settings(max_examples=200, deadline=None)
@given(name=st.one_of(_names, st.just(("raw", FILE)), st.just(("raw", "manifest.json"))))
def test_empty_store_serves_nothing(name: tuple[str, str]) -> None:
    for method in ("get", "head"):
        assert getattr(EMPTY, method)(_url(name)).status_code == 404


def test_exact_name_returns_the_file() -> None:
    response = FULL.get(RUNTIME_PREFIX + FILE)
    assert response.status_code == 200
    assert response.content == CONTENT

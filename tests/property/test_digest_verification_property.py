"""Property 5: Digest verification.

*For any* bytes, the hash computed by the chunked download equals ``hashlib.sha256(bytes)``, and the check accepts
the bytes exactly when that hash and the length match the planned digest and size; any change, truncation or
extension of the bytes is refused.

**Validates: Requirements 1.6**
"""

from __future__ import annotations

import asyncio
import hashlib
import tempfile
from pathlib import Path
from unittest import mock

import httpx
from hypothesis import given, settings, strategies as st

from server.workers import runtime_installers as ri
from server.workers.runtime_installers import ReleaseChecker, RuntimeStore

TAG = "v1.2.3"
ASSET_URL = f"https://github.com/ollama/ollama/releases/download/{TAG}/OllamaSetup.exe"

_bodies = st.binary(min_size=1, max_size=4096)


def _release(size: int, sha256: str) -> dict:
    return {
        "tag_name": TAG,
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": "OllamaSetup.exe",
                "size": size,
                "digest": f"sha256:{sha256}",
                "browser_download_url": ASSET_URL,
            }
        ],
    }


def _run_check(root: Path, release: dict, served: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == ri.RELEASE_API_URL:
            return httpx.Response(200, json=release)
        if str(request.url) == ASSET_URL:
            return httpx.Response(200, content=served)
        return httpx.Response(404)

    async def audit(event) -> None:
        return None

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            store = RuntimeStore(root)
            state = await ReleaseChecker(store, client, audit).check_once()
            return store, state

    return asyncio.run(go())


@st.composite
def _scenario(draw):
    original = draw(_bodies)
    kind = draw(st.sampled_from(["same", "flip", "truncate", "extend"]))
    if kind == "same":
        served = original
    elif kind == "flip":
        index = draw(st.integers(0, len(original) - 1))
        delta = draw(st.integers(1, 255))
        served = original[:index] + bytes([original[index] ^ delta]) + original[index + 1 :]
    elif kind == "truncate":
        served = original[: draw(st.integers(0, len(original) - 1))]
    else:
        served = original + draw(st.binary(min_size=1, max_size=64))
    return original, served, kind, draw(st.integers(1, 512))


@settings(max_examples=100, deadline=None)
@given(data=_scenario())
def test_download_is_accepted_exactly_when_size_and_digest_match(data):
    original, served, kind, chunk_size = data
    planned_digest = hashlib.sha256(original).hexdigest()
    release = _release(len(original), planned_digest)

    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ri, "CHUNK_SIZE", chunk_size):
        root = Path(tmp) / "store"
        store, state = _run_check(root, release, served)

        accepted = served == original
        assert (hashlib.sha256(served).hexdigest() == planned_digest and len(served) == len(original)) == accepted

        if accepted:
            assert state.result == "updated" and state.tag == TAG
            manifest = store.manifest()
            assert manifest is not None
            assert manifest.sha256 == hashlib.sha256(served).hexdigest()
            assert manifest.size == len(served)
            assert (root / manifest.file).read_bytes() == original
        else:
            assert state.result == "failed"
            expected = "digest_mismatch" if kind == "flip" else "size_mismatch"
            assert state.cause == expected
            assert store.manifest() is None
            assert [p.name for p in root.iterdir() if p.name.startswith(("OllamaSetup-", ".download-"))] == []

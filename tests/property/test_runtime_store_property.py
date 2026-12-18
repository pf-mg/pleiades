"""Store consistency under failures.

For any sequence of check outcomes (updated with random bytes, unchanged, or a failure injected before the rename,
between the rename and the manifest replace, or after the manifest replace), `RuntimeStore.manifest()` is either
None or names a file that exists with the manifest size and SHA-256; a manifest that was valid stays valid and keeps
its tag after a failed install; at most one `OllamaSetup-*.exe` is not named by the manifest; and no `.download-*`
file remains once a check ends.

**Validates: Requirements 1.6, 1.7, 1.8, 1.9**
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from unittest import mock

from hypothesis import given, settings, strategies as st

from server.workers.runtime_installers import (
    INSTALLER_PREFIX,
    INSTALLER_SUFFIX,
    TEMP_PREFIX,
    Download,
    RuntimeStore,
)

_tag = st.builds(
    lambda a, b, c: f"v{a}.{b}.{c}",
    st.integers(0, 3),
    st.integers(0, 3),
    st.integers(0, 3),
)
_step = st.tuples(
    _tag,
    st.binary(min_size=1, max_size=64),
    st.sampled_from(["ok", "unchanged", "before_rename", "between", "after"]),
)


def _run_check(store: RuntimeStore, tag: str, data: bytes, mode: str) -> bool:
    """Mimic one `check_once` download: temp file, install, temp always deleted. True when it installed."""
    temp = store.temp_file()
    try:
        temp.write_bytes(data)
        download = Download(tag=tag, url="https://github.com/x", size=len(data), sha256=hashlib.sha256(data).hexdigest())
        real_replace = os.replace
        calls = {"n": 0}

        def flaky_replace(src, dst):
            calls["n"] += 1
            if (mode == "before_rename" and calls["n"] == 1) or (mode == "between" and calls["n"] == 2):
                raise OSError("injected failure")
            return real_replace(src, dst)

        def failing_cleanup(self, keep):
            raise OSError("injected failure")

        with mock.patch("os.replace", flaky_replace):
            if mode == "after":
                with mock.patch.object(RuntimeStore, "_cleanup", failing_cleanup):
                    store.install(temp, download)
            else:
                store.install(temp, download)
        return True
    except OSError:
        return mode == "after"
    finally:
        temp.unlink(missing_ok=True)


def _assert_consistent(
    store: RuntimeStore, root: Path, expected_tag: str | None, cleanup_pending: bool = False
) -> None:
    """`cleanup_pending`: a failure after the manifest replace left older files; the next full install removes them."""
    names = {p.name for p in root.iterdir()}
    assert not [n for n in names if n.startswith(TEMP_PREFIX)]
    manifest = store.manifest()
    if expected_tag is None:
        assert manifest is None
    else:
        assert manifest is not None and manifest.tag == expected_tag
    installers = {n for n in names if n.startswith(INSTALLER_PREFIX) and n.endswith(INSTALLER_SUFFIX)}
    if manifest is not None:
        content = (root / manifest.file).read_bytes()
        assert len(content) == manifest.size
        assert hashlib.sha256(content).hexdigest() == manifest.sha256
        installers.discard(manifest.file)
    if not cleanup_pending:
        assert len(installers) <= 1


@settings(max_examples=200, deadline=None)
@given(steps=st.lists(_step, min_size=1, max_size=8))
def test_store_stays_consistent_under_failures(steps):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "store"
        store = RuntimeStore(root)
        expected_tag: str | None = None
        cleanup_pending = False
        for tag, data, mode in steps:
            current = store.manifest()
            if mode == "unchanged" or (current is not None and current.tag == tag):
                # plan_release returns Unchanged: nothing is downloaded or installed.
                if root.exists():
                    _assert_consistent(store, root, expected_tag, cleanup_pending)
                continue
            installed = _run_check(store, tag, data, mode)
            if installed:
                expected_tag = tag
                cleanup_pending = mode == "after"
            _assert_consistent(store, root, expected_tag, cleanup_pending)

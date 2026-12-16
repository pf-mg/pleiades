"""Property test for the Git working tree check in scripts/platform-ca.py.

Output inside a Git tree is refused

For any generated folder tree, ``inside_git_tree(path)`` is true exactly when
the path or one of its ancestors contains a ``.git`` entry.
"""
from __future__ import annotations

import importlib.util
import shutil
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, assume, given, settings, strategies as st

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "platform-ca.py"
_spec = importlib.util.spec_from_file_location("platform_ca_git", _PATH)
platform_ca = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(platform_ca)

_NAMES = st.text(alphabet="abcdefgh", min_size=1, max_size=4).filter(lambda n: n != "git")

# Each level: (directory name, marker kind). Markers: none, .git directory, .git file.
_LEVEL = st.tuples(_NAMES, st.sampled_from(["none", "none", "dir", "file"]))


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(levels=st.lists(_LEVEL, min_size=0, max_size=6), root_marker=st.booleans())
def test_inside_git_tree_iff_ancestor_has_git_entry(levels, root_marker):
    base = Path(tempfile.mkdtemp(prefix="plt-git-")).resolve()
    try:
        # The temp location itself must not be inside a Git tree for the oracle to hold.
        assume(not platform_ca.inside_git_tree(base))

        expected = False
        current = base
        if root_marker:
            (current / ".git").mkdir()
            expected = True
        for name, marker in levels:
            current = current / name
            current.mkdir(exist_ok=True)
            if marker == "dir":
                (current / ".git").mkdir(exist_ok=True)
                expected = True
            elif marker == "file" and not (current / ".git").exists():
                (current / ".git").write_text("gitdir: elsewhere\n")
                expected = True

        assert platform_ca.inside_git_tree(current) is expected
        assert platform_ca.inside_git_tree(str(current)) is expected
        # A not-yet-created child follows the same rule as its nearest ancestors.
        assert platform_ca.inside_git_tree(current / "new-store") is expected
    finally:
        shutil.rmtree(base, ignore_errors=True)

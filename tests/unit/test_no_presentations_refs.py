"""No tracked file refers to the removed presentations folder.


The needle is built from pieces so this file does not match itself.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NEEDLE = "docs" + "/" + "presentations" + "/"


def test_no_tracked_file_mentions_removed_folder():
    # One ``git grep`` over the index instead of reading every tracked file in Python.
    result = subprocess.run(
        ["git", "-C", str(REPO), "grep", "-l", "-I", "-F", "-e", NEEDLE, "-e", NEEDLE.replace("/", "\\")],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode in (0, 1), result.stderr
    offenders = result.stdout.split()
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files", NEEDLE], capture_output=True, text=True, check=True)
    offenders += tracked.stdout.split()
    assert offenders == [], f"files still refer to the removed folder: {offenders}"

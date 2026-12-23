"""Integration test of the neutrality scanner with synthetic terms.

Every term here is made up. The scanner runs as a
real subprocess inside a temporary Git repository.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from neutrality_support import SCRIPT, workspace

TERM = "zqexampleterm"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t" + "@" + "t.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t" + "@" + "t.invalid",
}


def scan(ws, *args, terms=True, terms_path=None):
    env = {k: v for k, v in os.environ.items() if k != "NEUTRALITY_TERMS_FILE"}
    env.update({"HOME": str(ws.home), "USERPROFILE": str(ws.home)})
    if terms_path is not None:
        env["NEUTRALITY_TERMS_FILE"] = str(terms_path)
    elif terms:
        ws.terms_file.write_text(f"# synthetic\n\n{TERM}\n", encoding="utf-8")
        env["NEUTRALITY_TERMS_FILE"] = str(ws.terms_file)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ws.repo, env=env, capture_output=True, text=True, encoding="utf-8",
    )
    return result.returncode, result.stdout, result.stderr


def commit_all(ws, message="init"):
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "-C", str(ws.repo), "add", "-A"], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(ws.repo), "commit", "-q", "-m", message], check=True, capture_output=True, env=env)


def test_exit_0_for_clean_repo():
    with workspace({"a.txt": "nothing relevant\n"}) as ws:
        code, out, err = scan(ws)
    assert (code, out) == (0, "")
    assert "findings=0" in err


def test_exit_1_for_content_term_reports_path_and_line_only():
    with workspace({"a.txt": f"ok\nsee {TERM.upper()} here\n"}) as ws:
        code, out, err = scan(ws)
    assert code == 1
    assert out.splitlines() == ["a.txt:2: term"]
    assert TERM not in (out + err).lower()


def test_exit_2_for_missing_terms_file_without_echo():
    with workspace({"a.txt": "x\n"}) as ws:
        code, out, err = scan(ws, terms=False, terms_path=ws.root / "absent.txt")
    assert code == 2
    assert out == ""
    assert "error:" in err


def test_exit_2_for_unreadable_or_empty_terms_without_echo_of_contents():
    with workspace({"a.txt": "x\n"}) as ws:
        ws.terms_file.write_bytes(TERM.encode() + b"\n\xff\xfe\n")
        code_bad, out_bad, err_bad = scan(ws, terms=False, terms_path=ws.terms_file)
        ws.terms_file.write_text(f"# {TERM}\n", encoding="utf-8")
        code_empty, out_empty, err_empty = scan(ws, terms=False, terms_path=ws.terms_file)
    assert (code_bad, code_empty) == (2, 2)
    assert TERM not in out_bad + err_bad + out_empty + err_empty


def test_tree_scans_the_committed_content_not_the_work_tree():
    with workspace({"a.txt": f"{TERM}\n"}) as ws:
        commit_all(ws)
        (ws.repo / "a.txt").write_text("cleaned\n", encoding="utf-8")
        code_tree, out_tree, _ = scan(ws, "--tree", "HEAD")
        code_work, out_work, _ = scan(ws)
        bad_ref = scan(ws, "--tree", "no-such-ref")
    assert (code_tree, out_tree.splitlines()) == (1, ["a.txt:1: term"])
    assert (code_work, out_work) == (0, "")
    assert bad_ref[0] == 2


def test_commit_message_scanning(tmp_path):
    with workspace({"a.txt": "clean\n"}) as ws:
        dirty = tmp_path / "msg-dirty.txt"
        dirty.write_text(f"subject\n\nabout {TERM}\n", encoding="utf-8")
        clean = tmp_path / "msg-clean.txt"
        clean.write_text("subject\n\nbody\n", encoding="utf-8")
        binary = tmp_path / "msg-bin.txt"
        binary.write_bytes(b"\xff\x00")
        res_dirty = scan(ws, "--commit-message", str(dirty))
        res_clean = scan(ws, "--commit-message", str(clean))
        res_missing = scan(ws, "--commit-message", str(tmp_path / "nope.txt"))
        res_binary = scan(ws, "--commit-message", str(binary))
    assert res_dirty[0] == 1 and res_dirty[1].splitlines() == ["<commit-message>:3: term"]
    assert TERM not in res_dirty[1] + res_dirty[2]
    assert res_clean[0] == 0
    assert res_missing[0] == 2
    assert res_binary[0] == 2


def test_commit_message_mode_does_not_scan_the_work_tree(tmp_path):
    with workspace({"a.txt": f"{TERM}\n"}) as ws:
        clean = tmp_path / "msg-clean.txt"
        clean.write_text("subject\n", encoding="utf-8")
        with_message = scan(ws, "--commit-message", str(clean))
        whole_tree = scan(ws)
    assert with_message[0] == 0 and with_message[1] == ""
    assert whole_tree[0] == 1


def test_binary_files_are_skipped_and_counted():
    with workspace({"b.bin": TERM.encode() + b"\x00", "a.txt": "ok\n"}) as ws:
        code, out, err = scan(ws, "--list-binaries")
    assert code == 0
    assert out.splitlines() == ["binary: b.bin"]
    assert "binaries_skipped=1" in err


@pytest.mark.parametrize("where", ["inside", "outside"])
def test_inventory_location_rule(where):
    with workspace({"a.txt": f"{TERM}\n"}) as ws:
        target = ws.repo / "inv.json" if where == "inside" else ws.root / "out" / "inv.json"
        code, _out, err = scan(ws, "--inventory", str(target))
        written = target.exists()
    if where == "inside":
        assert (code, written) == (2, False)
        assert "outside the repository" in err
    else:
        assert (code, written) == (1, True)
        assert TERM not in target.name

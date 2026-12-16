"""Shared helpers for the neutrality scanner tests (synthetic data only).

``tests/`` is on ``sys.path`` (rootdir conftest), so test modules in any
subdirectory can ``import neutrality_support``.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "scan-neutrality.py"

_SPEC = importlib.util.spec_from_file_location("scan_neutrality_under_test", SCRIPT)
sn = importlib.util.module_from_spec(_SPEC)
sys.modules["scan_neutrality_under_test"] = sn
_SPEC.loader.exec_module(sn)

# Filler words never contain "z", "q", digits or punctuation, so they can not
# contain a synthetic term (which always starts with "zq") nor trigger a generic check.
FILLER_ALPHABET = "abcdefghij "
TERM_ALPHABET = "abcdefghijklmnoprstuvwxyz"

_ACCENTED = {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú"}


def variant(term: str, choices: list[str]) -> str:
    """Mixed-case / accented spelling of a term. choices items: plain|upper|accent."""
    out = []
    for index, char in enumerate(term):
        kind = choices[index % len(choices)] if choices else "plain"
        if kind == "upper":
            out.append(char.upper())
        elif kind == "accent":
            out.append(_ACCENTED.get(char, char))
        else:
            out.append(char)
    return "".join(out)


@dataclass
class Workspace:
    root: Path
    repo: Path
    home: Path
    terms_file: Path
    fake_git: bool = False


@contextlib.contextmanager
def workspace(
    files: Mapping[str, bytes | str] | None = None, *, git: bool = True
) -> Iterator[Workspace]:
    """A temp repo (``repo``), an isolated home dir and a terms path, all under one root.

    ``git=True`` runs a real ``git init`` (integration tests). ``git=False`` skips it and
    ``run_scanner`` answers the scanner's two Git queries from the directory, which keeps
    property tests at milliseconds per example instead of a subprocess each.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        repo, home = root / "repo", root / "home"
        repo.mkdir()
        home.mkdir()
        if git:
            subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        for rel, content in (files or {}).items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        yield Workspace(root, repo, home, root / "terms.txt", fake_git=not git)


def write_terms(ws: Workspace, terms: list[str]) -> Path:
    ws.terms_file.write_text("\n".join(terms) + "\n", encoding="utf-8")
    return ws.terms_file


def _fake_git(repo: Path, args: list[str]) -> bytes:
    """Stand-in for ``sn._git`` covering ``ls-files`` and ``rev-parse --show-toplevel``."""
    if args[0] == "ls-files":
        names = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file())
        return b"".join(n.encode() + b"\0" for n in names)
    if args[:2] == ["rev-parse", "--show-toplevel"]:
        return str(repo).encode()
    raise AssertionError(f"git-less workspace does not support {args}")


def run_scanner(
    ws: Workspace,
    argv: list[str] | None = None,
    terms_file: Path | None = None,
) -> tuple[int, str, str]:
    """Run ``main`` in-process inside the repo, with an isolated environment.

    Without ``terms_file`` no Terms_File is configured (the home dir is empty).
    """
    env_patch = {"HOME": str(ws.home), "USERPROFILE": str(ws.home)}
    saved = {k: os.environ.get(k) for k in (*env_patch, sn.TERMS_ENV_VAR)}
    cwd = Path.cwd()
    out, err = io.StringIO(), io.StringIO()
    try:
        os.environ.update(env_patch)
        os.environ.pop(sn.TERMS_ENV_VAR, None)
        if terms_file is not None:
            os.environ[sn.TERMS_ENV_VAR] = str(terms_file)
        os.chdir(ws.repo)
        real_git = sn._git
        if ws.fake_git:
            sn._git = _fake_git
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sn.main(list(argv or []))
    finally:
        if ws.fake_git:
            sn._git = real_git
        os.chdir(cwd)
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    return code, out.getvalue(), err.getvalue()

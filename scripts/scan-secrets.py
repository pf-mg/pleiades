#!/usr/bin/env python
"""Scan tracked files for leaked credentials and real internal IPs.

Scans every file listed by `git ls-files`, except docs/brand/**. Prints only `path:line: <pattern label>`, never the matched value.
Real values (real node token, real IPs) always fail the scan. The `demo-*`\nplaceholders only produce a warning in the allowlisted development files below\nand fail everywhere else. Exits with status 1 on any failure, 0 otherwise.

The real node token is not stored in this file. Only its SHA-256 hash is, and
every UUID-shaped candidate found in the scanned files is compared by hash.
"""

import fnmatch
import hashlib
import re
import subprocess
import sys
from pathlib import Path

EXCLUDED_PREFIXES = ("docs/brand/",)

# Development files where the intentional `demo-*` defaults are allowed.
# Matches only warn; they never fail the scan. Changing these values would
# break tests and local dev defaults.
DEMO_ALLOWLIST = (
    "server/legacy/config.py",
    "worker/cli/config.py",
    "server/privacy/sanitizer.py",
    "pleiades-observatory/app.py",
    "tests/conftest.py",
    "tests/server/test_auth.py",
    "tests/server/test_env_fallback.py",
    "tests/server/test_legacy_routes.py",
    "scripts/test-*.sh",
)
DEMO_LABELS = ("demo-admin-key", "demo-node-token", "demo-worker-token")


def is_demo_allowed(path: str, label: str) -> bool:
    rel = path.replace("\\", "/")
    return label in DEMO_LABELS and any(fnmatch.fnmatch(rel, g) for g in DEMO_ALLOWLIST)


# Plain-text patterns: (label, compiled regex).
LITERAL_PATTERNS = [
    ("demo-admin-key", re.compile(re.escape("demo-admin-key"))),
    ("demo-node-token", re.compile(re.escape("demo-node-token"))),
    ("demo-worker-token", re.compile(re.escape("demo-worker-token"))),
    ("real-server-ip", re.compile(r"(?<![\d.])10\.32\.0\.47(?![\d])")),
    ("real-workstation-ip", re.compile(r"(?<![\d.])10\.32\.3\.8(?![\d])")),
]

# A non-empty literal value assigned to the vLLM API key (empty values, variable
# references and <placeholders> are fine). Only the label is ever printed.
VLLM_KEY_ASSIGNMENT = re.compile(
    r"PLEIADES_VLLM_API_KEY[\"']?\s*[=:]\s*[\"']?(?![\"'\s<$#{]|$)[^\s\"'#]+"
)
LITERAL_PATTERNS.append(("vllm-api-key-assignment", VLLM_KEY_ASSIGNMENT))

# SHA-256 of the lowercase, canonical form of the leaked node token.
NODE_TOKEN_SHA256 = "61cf10a836bf59899467aa941eb91b205e3807301ff0e2f45c307dcab76bea93"
NODE_TOKEN_LABEL = "real-node-token (matched by hash)"
UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def list_tracked_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8", errors="replace")
    return [p for p in out.split("\0") if p]


def is_excluded(path: str) -> bool:
    return path.replace("\\", "/").startswith(EXCLUDED_PREFIXES)


def scan_text(text: str) -> list[tuple[int, str]]:
    """Return (line_number, label) findings for the given text."""
    findings: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, regex in LITERAL_PATTERNS:
            if regex.search(line):
                findings.append((lineno, label))
        for candidate in UUID_RE.findall(line):
            digest = hashlib.sha256(candidate.lower().encode()).hexdigest()
            if digest == NODE_TOKEN_SHA256:
                findings.append((lineno, NODE_TOKEN_LABEL))
    return findings


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    try:
        files = list_tracked_files(root)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        print(f"Error: could not run 'git ls-files': {exc.__class__.__name__}", file=sys.stderr)
        return 2

    # This file defines the patterns, so it would match itself.
    self_rel = Path(__file__).resolve().relative_to(root).as_posix()

    total = 0
    warnings = 0
    for rel in files:
        if is_excluded(rel) or rel.replace("\\", "/") == self_rel:
            continue
        path = root / rel
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue  # binary file
        text = data.decode("utf-8", errors="replace")
        for lineno, label in scan_text(text):
            if is_demo_allowed(rel, label):
                print(f"{rel}:{lineno}: warning: {label} (allowlisted dev default)")
                warnings += 1
                continue
            print(f"{rel}:{lineno}: {label}")
            total += 1

    if total:
        print(f"Found {total} occurrence(s).", file=sys.stderr)
        return 1
    print(f"No occurrences found ({warnings} allowlisted demo warning(s)).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

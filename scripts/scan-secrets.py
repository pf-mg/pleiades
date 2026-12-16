#!/usr/bin/env python
"""Scan tracked files for leaked credentials and internal addresses.

Scans every file listed by `git ls-files`, except docs/brand/**. Prints only
`path:line: <pattern label>`, never the matched value.

Generic rules: PEM private keys, certificate/key files, private-network IPv4
addresses (`secret:private-ip`) and the old `demo-*` placeholder credentials.
Docs and tests must use the reserved example ranges (192.0.2.x, 198.51.100.x,
203.0.113.x). Institution-specific patterns are read from the untracked file
`.scan-local.txt` at the repo root (one regex or literal per line, `#` for
comments); see `.scan-local.example.txt`.

There is no allowlist. The only exemption: the vendored `gateway/` tree is not
checked for `secret:private-key`, `secret:cert-file` and `secret:private-ip` (see docs/decisions.md).
Exits with status 1 on any failure, 0 otherwise.

The real worker token is not stored in this file. Only its SHA-256 hash is, and
every UUID-shaped candidate found in the scanned files is compared by hash.
"""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

EXCLUDED_PREFIXES = ("docs/brand/",)

# Vendored upstream tree: exempt only from the private-key, cert-file and private-ip rules.
VENDORED_PREFIX = "gateway/"
VENDORED_EXEMPT_LABELS = ("secret:private-key", "secret:cert-file", "secret:private-ip")

LOCAL_PATTERNS_FILE = ".scan-local.txt"
LOCAL_PATTERN_LABEL = "secret:local-pattern"

# Private-network IPv4 (10/8, 172.16/12, 192.168/16). Octets are range-checked.
PRIVATE_IP_LABEL = "secret:private-ip"
PRIVATE_IP_RE = re.compile(
    r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|192\.168(?:\.\d{1,3}){2})(?![\d])"
)


def _valid_octets(text: str) -> bool:
    return all(int(part) <= 255 for part in text.split("."))

# Plain-text patterns: (label, compiled regex).
LITERAL_PATTERNS = [
    ("demo-admin-key", re.compile(re.escape("demo-admin-key"))),
    ("demo-node-token", re.compile(re.escape("demo-node-token"))),
    ("demo-worker-token", re.compile(re.escape("demo-worker-token"))),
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


# PEM private key block header. Built from pieces so this file never matches itself.
PRIVATE_KEY_LABEL = "secret:private-key"
PRIVATE_KEY_RE = re.compile(r"-{5}BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-{5}")

# Certificate and key files, by extension. Never allowlisted.
CERT_FILE_LABEL = "secret:cert-file"
CERT_FILE_EXTENSIONS = (".key", ".pem", ".crt", ".cer", ".p12", ".pfx", ".csr")


def is_cert_file(path: str) -> bool:
    return path.replace("\\", "/").lower().endswith(CERT_FILE_EXTENSIONS)


def list_tracked_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8", errors="replace")
    return [p for p in out.split("\0") if p]


def load_local_patterns(root: Path) -> list[re.Pattern[str]]:
    """Patterns from the untracked `.scan-local.txt`; empty if the file is absent.

    Each non-blank, non-`#` line is a regex; a line that is not a valid regex is
    matched as a literal. Matching is case-insensitive.
    """
    path = root / LOCAL_PATTERNS_FILE
    if not path.is_file():
        return []
    patterns: list[re.Pattern[str]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            patterns.append(re.compile(line, re.IGNORECASE))
        except re.error:
            patterns.append(re.compile(re.escape(line), re.IGNORECASE))
    return patterns


def is_vendored_exempt(path: str, label: str) -> bool:
    """True when `label` is not enforced for `path` (vendored gateway tree only)."""
    return path.replace("\\", "/").startswith(VENDORED_PREFIX) and label in VENDORED_EXEMPT_LABELS


def is_excluded(path: str) -> bool:
    return path.replace("\\", "/").startswith(EXCLUDED_PREFIXES)


def scan_text(
    text: str, local_patterns: list[re.Pattern[str]] | None = None
) -> list[tuple[int, str]]:
    """Return (line_number, label) findings for the given text."""
    findings: list[tuple[int, str]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, regex in LITERAL_PATTERNS:
            if regex.search(line):
                findings.append((lineno, label))
        if PRIVATE_KEY_RE.search(line):
            findings.append((lineno, PRIVATE_KEY_LABEL))
        if any(_valid_octets(m.group(0)) for m in PRIVATE_IP_RE.finditer(line)):
            findings.append((lineno, PRIVATE_IP_LABEL))
        if local_patterns and any(p.search(line) for p in local_patterns):
            findings.append((lineno, LOCAL_PATTERN_LABEL))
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

    local_patterns = load_local_patterns(root)
    total = 0
    for rel in files:
        if is_excluded(rel) or rel.replace("\\", "/") == self_rel:
            continue
        if is_cert_file(rel) and not is_vendored_exempt(rel, CERT_FILE_LABEL):
            print(f"{rel}: {CERT_FILE_LABEL}")
            total += 1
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
        for lineno, label in scan_text(text, local_patterns):
            if is_vendored_exempt(rel, label):
                continue
            print(f"{rel}:{lineno}: {label}")
            total += 1

    if total:
        print(f"Found {total} occurrence(s).", file=sys.stderr)
        return 1
    print("No occurrences found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

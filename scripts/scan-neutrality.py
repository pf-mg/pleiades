#!/usr/bin/env python3
"""Neutrality scanner: pure helper functions.

Finds configured terms and generic patterns (private IPs, government
domains, e-mail addresses) in tracked files. Standard library only.
Exit codes: 0 no violation, 1 violation found, 2 configuration error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

TERMS_ENV_VAR = "NEUTRALITY_TERMS_FILE"

LABEL_TERM = "term"
LABEL_PATH_TERM = "path-term"
LABEL_PRIVATE_IP = "private-ip"
LABEL_GOV_DOMAIN = "gov-domain"
LABEL_EMAIL = "email"
UPSTREAM_PREFIX = "gateway/"

INVENTORY_ACTIONS = ("rewrite", "placeholder", "rename-key", "delete-file")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int | None  # None for a match in the file path
    label: str  # term | path-term | private-ip | gov-domain | email


@dataclass(frozen=True)
class InventoryEntry:
    path: str
    line: int | None
    action: str  # rewrite | placeholder | rename-key | delete-file
    needs_approval: bool  # True when action == "delete-file"


def normalize(text: str) -> str:
    """Casefold and strip diacritics (NFKD, drop combining marks)."""
    current = text
    # Repeat until stable so the result is idempotent for exotic characters.
    for _ in range(4):
        decomposed = unicodedata.normalize("NFKD", current.casefold())
        nxt = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
        if nxt == current:
            break
        current = nxt
    return current


def load_terms(path: Path) -> list[str]:
    """Read a terms file. Skip blank lines and lines starting with '#'."""
    terms: list[str] = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            term = normalize(line)
            if term:
                terms.append(term)
    return terms


def resolve_terms_path(env: Mapping[str, str]) -> Path | None:
    """NEUTRALITY_TERMS_FILE, else ~/.neutrality/terms.txt if it exists, else None."""
    configured = env.get(TERMS_ENV_VAR)
    if configured:
        return Path(configured)
    home = env.get("USERPROFILE") or env.get("HOME") or os.path.expanduser("~")
    default = Path(home) / ".neutrality" / "terms.txt"
    return default if default.is_file() else None


def scan_text(lines: Iterable[str], terms: list[str], whole_words: bool = False) -> list[int]:
    """Return 1-based numbers of lines that contain any term (normalized match).

    With whole_words, a term must not touch letters or digits on either side, so
    short terms do not match inside hashes or base64 data.
    """
    wanted = [t for t in (normalize(t) for t in terms) if t]
    if not wanted:
        return []
    if whole_words:
        pattern = re.compile("|".join(rf"(?<![0-9a-z+/=]){re.escape(w)}(?![0-9a-z+/=])" for w in wanted))
        match = lambda text: pattern.search(text) is not None
    else:
        match = lambda text: any(term in text for term in wanted)
    hits: list[int] = []
    for number, line in enumerate(lines, start=1):
        if match(normalize(line)):
            hits.append(number)
    return hits


_PRIVATE_IP_RE = re.compile(
    r"(?<![\d.])(?:"
    r"10(?:\.\d{1,3}){3}"
    r"|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
    r"|192\.168(?:\.\d{1,3}){2}"
    r")(?![\d])"
)
_GOV_DOMAIN_RE = re.compile(
    r"(?<![A-Za-z0-9-])(?:[A-Za-z0-9-]+\.)+gov(?:\.[A-Za-z]{2})?(?![A-Za-z0-9-])",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]*[A-Za-z][A-Za-z0-9-]*"
    r"(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![A-Za-z0-9-])"
)


def _valid_octets(match_text: str) -> bool:
    return all(int(part) <= 255 for part in match_text.split("."))


def generic_checks(line: str) -> list[str]:
    """Return labels of generic patterns found in a line (no term list needed)."""
    labels: list[str] = []
    if any(_valid_octets(m.group(0)) for m in _PRIVATE_IP_RE.finditer(line)):
        labels.append(LABEL_PRIVATE_IP)
    if _GOV_DOMAIN_RE.search(line):
        labels.append(LABEL_GOV_DOMAIN)
    if _EMAIL_RE.search(line):
        labels.append(LABEL_EMAIL)
    return labels


def is_binary(data: bytes) -> bool:
    """True if data has a NUL byte or is not valid UTF-8."""
    if b"\x00" in data:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def format_finding(finding: Finding) -> str:
    """Format as 'path:line: label' or 'path: label'. Never includes the term."""
    if finding.line is None:
        return f"{finding.path}: {finding.label}"
    return f"{finding.path}:{finding.line}: {finding.label}"


# --------------------------------------------------------------------------
# Command line interface
# --------------------------------------------------------------------------

EXIT_OK = 0
EXIT_VIOLATION = 1
EXIT_CONFIG = 2

COMMIT_MESSAGE_PATH = "<commit-message>"


class ConfigError(Exception):
    """Configuration error. The message must never contain file contents."""


def _git(repo: Path, args: list[str]) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ConfigError("git command failed") from exc
    return result.stdout


def list_tracked(repo: Path) -> list[str]:
    """Tracked plus untracked-but-not-ignored paths (what a commit could add)."""
    out = _git(repo, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    seen: dict[str, None] = {}
    for p in out.split(b"\0"):
        if p:
            seen[p.decode("utf-8", "replace")] = None
    return list(seen)


def list_tree(repo: Path, ref: str) -> list[str]:
    """Paths of all files in a commit tree."""
    out = _git(repo, ["ls-tree", "-r", "-z", "--name-only", ref])
    return [p.decode("utf-8", "replace") for p in out.split(b"\0") if p]


def _read_disk(repo: Path, rel: str) -> bytes | None:
    try:
        return (repo / rel).read_bytes()
    except OSError:
        return None


def _read_tree(repo: Path, ref: str, rel: str) -> bytes | None:
    try:
        return _git(repo, ["cat-file", "blob", f"{ref}:{rel}"])
    except ConfigError:
        return None


def scan_content(
    path: str, data: bytes, terms: list[str]
) -> list[Finding]:
    """Findings for the content of one text file."""
    lines = data.decode("utf-8").splitlines()
    found: dict[tuple[int, str], Finding] = {}
    upstream = path.replace("\\", "/").startswith(UPSTREAM_PREFIX)
    for number in scan_text(lines, terms, whole_words=upstream):
        found[(number, LABEL_TERM)] = Finding(path, number, LABEL_TERM)
    # Upstream code imported in gateway/ (LiteLLM) keeps its own sample e-mails and
    # private IPs; only institutional terms are checked there. Files Pleiades adds
    # under gateway/ are listed in gateway/UPSTREAM.md and reviewed by hand.
    generic = not upstream
    for number, line in enumerate(lines, start=1):
        for label in (generic_checks(line) if generic else ()):
            found[(number, label)] = Finding(path, number, label)
    return sorted(found.values(), key=lambda f: (f.line or 0, f.label))


def scan_path(path: str, terms: list[str]) -> list[Finding]:
    if terms and scan_text([path], terms):
        return [Finding(path, None, LABEL_PATH_TERM)]
    return []


def propose_action(finding: Finding) -> InventoryEntry:
    """Propose a neutralization action. Never includes the matched text."""
    path = finding.path
    name = path.rsplit("/", 1)[-1]
    if finding.label == LABEL_PATH_TERM:
        action = "delete-file"
    elif "prompt" in name.casefold() and path.startswith("docs/"):
        action = "delete-file"
    elif finding.label in (LABEL_PRIVATE_IP, LABEL_GOV_DOMAIN, LABEL_EMAIL):
        action = "placeholder"
    elif name.startswith(".env") or name.endswith((".env", ".example")):
        action = "rename-key"
    else:
        action = "rewrite"
    return InventoryEntry(path, finding.line, action, action == "delete-file")


def write_inventory(out: Path, findings: list[Finding]) -> None:
    entries = [propose_action(f) for f in findings]
    payload = [
        {
            "path": e.path,
            "line": e.line,
            "action": e.action,
            "needs_approval": e.needs_approval,
        }
        for e in entries
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _default_inventory_path(env: Mapping[str, str]) -> Path:
    home = env.get("USERPROFILE") or env.get("HOME") or os.path.expanduser("~")
    return Path(home) / ".neutrality" / "inventory.json"


def _load_terms_or_none(
    env: Mapping[str, str],
) -> list[str] | None:
    """Terms list, None when no Terms_File is configured. Raises ConfigError."""
    terms_path = resolve_terms_path(env)
    if terms_path is None:
        return None
    try:
        terms = load_terms(terms_path)
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError("terms file is missing or unreadable") from exc
    if not terms:
        raise ConfigError("terms file has no terms")
    return terms


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Scan tracked files for institutional terms and generic patterns."
    )
    parser.add_argument(
        "--list-binaries", action="store_true", help="list skipped binary paths"
    )
    parser.add_argument(
        "--inventory",
        nargs="?",
        const="",
        metavar="OUT",
        help="write the neutralization inventory (default: ~/.neutrality/inventory.json)",
    )
    parser.add_argument(
        "--commit-message", metavar="FILE", help="scan a commit message file"
    )
    parser.add_argument(
        "--tree", metavar="REF", help="scan the tree of a commit instead of the work tree"
    )
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    env = os.environ
    repo = Path.cwd()

    try:
        top = _git(repo, ["rev-parse", "--show-toplevel"]).decode().strip()
        repo = Path(top)
        terms = _load_terms_or_none(env)
        inventory_out: Path | None = None
        if args.inventory is not None:
            inventory_out = (
                Path(args.inventory)
                if args.inventory
                else _default_inventory_path(env)
            )
            resolved = inventory_out.resolve()
            if resolved == repo.resolve() or repo.resolve() in resolved.parents:
                raise ConfigError("inventory must be written outside the repository")
        if args.tree:
            paths = list_tree(repo, args.tree)
        elif args.commit_message:
            # Hook de commit-msg: só a mensagem é verificada. Varrer a árvore inteira levava minutos.
            paths = []
        else:
            paths = list_tracked(repo)
        message_data: bytes | None = None
        if args.commit_message:
            try:
                message_data = Path(args.commit_message).read_bytes()
            except OSError as exc:
                raise ConfigError("commit message file is unreadable") from exc
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG

    if terms is None:
        print(
            "warning: no terms file configured; running generic checks only",
            file=sys.stderr,
        )
    active_terms = terms or []

    findings: list[Finding] = []
    binaries: list[str] = []
    missing = 0

    for rel in paths:
        findings.extend(scan_path(rel, active_terms))
        data = (
            _read_tree(repo, args.tree, rel)
            if args.tree
            else _read_disk(repo, rel)
        )
        if data is None:
            missing += 1
            continue
        if is_binary(data):
            binaries.append(rel)
            continue
        findings.extend(scan_content(rel, data, active_terms))

    if message_data is not None:
        if is_binary(message_data):
            print("error: commit message is not valid UTF-8 text", file=sys.stderr)
            return EXIT_CONFIG
        findings.extend(scan_content(COMMIT_MESSAGE_PATH, message_data, active_terms))
        findings.extend(scan_path(COMMIT_MESSAGE_PATH, []))

    for finding in findings:
        print(format_finding(finding))

    if args.list_binaries:
        for rel in binaries:
            print(f"binary: {rel}")

    if inventory_out is not None:
        try:
            write_inventory(inventory_out, findings)
        except OSError:
            print("error: cannot write inventory", file=sys.stderr)
            return EXIT_CONFIG
        print(f"inventory written: {inventory_out}", file=sys.stderr)

    print(
        f"summary: files={len(paths)} findings={len(findings)} "
        f"binaries_skipped={len(binaries)} missing={missing}",
        file=sys.stderr,
    )
    return EXIT_VIOLATION if findings else EXIT_OK


def _make_streams_robust() -> None:
    """Never fail on unencodable characters in paths (e.g. cp1252 consoles)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


if __name__ == "__main__":
    _make_streams_robust()
    sys.exit(main(sys.argv[1:]))

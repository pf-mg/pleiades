#!/usr/bin/env python3
"""Point the panel's upstream documentation, community and sales links at the local documentation page.

The panel must not send the administrator to services of the upstream project (documentation site,
community chat, sales forms, release feed) and must not carry hosts that collect data. This script
rewrites those URLs, in the dashboard sources, in the panel texts and in the provider catalog the
panel loads, to the local "Documentation" screen (``/ui/documentation``). It is idempotent, so it can
be run again after each upstream update (see ``gateway/UPSTREAM.md``).

Usage: ``python scripts/localize-panel-links.py [--check]``. With ``--check`` nothing is written and
the exit code is 1 when a file would change.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATEWAY = ROOT / "gateway" / "litellm"
DASHBOARD = GATEWAY / "ui" / "litellm-dashboard"

LOCAL_DOCUMENTATION = "/ui/documentation"

SCANNED_DIRECTORIES = (DASHBOARD / "src",)
EXTRA_FILES = (GATEWAY / "proxy" / "public_endpoints" / "provider_create_fields.json",)
SOURCE_SUFFIXES = frozenset({".ts", ".tsx", ".json"})
SKIPPED_FILE_NAMES = frozenset({"schema.d.ts"})

UPSTREAM_HOSTS = (
    r"(?:docs|www|models)\.litellm\.ai",
    r"litellm\.ai",
    r"litellm\.vercel\.app",
    r"github\.com/BerriAI",
    r"raw\.githubusercontent\.com/BerriAI",
    r"discord\.gg/wuPM9dRgDw",
    r"calendly\.com",
    r"forms\.gle/W3U4PZpJGFHWtHyA9",
)
URL_TAIL = r"(?:\$\{[^}]*\}|[^\s\"'`<>)\]}\\,])*"
UPSTREAM_URL = re.compile(r"https?://(?:" + "|".join(UPSTREAM_HOSTS) + ")" + URL_TAIL)


def localize(text: str) -> str:
    return UPSTREAM_URL.sub(LOCAL_DOCUMENTATION, text)


def candidate_files() -> Iterator[Path]:
    for directory in SCANNED_DIRECTORIES:
        for path in sorted(directory.rglob("*")):
            if path.is_file() and path.suffix in SOURCE_SUFFIXES and path.name not in SKIPPED_FILE_NAMES:
                yield path
    yield from EXTRA_FILES


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="do not write, fail when a file would change")
    args = parser.parse_args()
    changed = 0
    for path in candidate_files():
        original = path.read_bytes().decode("utf-8")
        updated = localize(original)
        if updated == original:
            continue
        changed += 1
        print(f"{'would change' if args.check else 'localized'}: {path.relative_to(ROOT)}")
        if not args.check:
            path.write_bytes(updated.encode("utf-8"))
    return 1 if (args.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())

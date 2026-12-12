#!/usr/bin/env python3
"""Rewrite the product name in the texts the panel shows (Requirement 4.1).

The panel texts live in ``gateway/litellm/ui/litellm-dashboard/src/i18n/locales/*.json`` and in the
provider catalog the panel loads (``litellm/proxy/public_endpoints/provider_create_fields.json``). They come
from the upstream with the upstream product name. This script swaps the name for "Pleiades" while
keeping identifiers that are part of an API or database contract (``LiteLLM_<Table>``,
``litellm_params``, ``x-litellm-*`` headers). It is idempotent, so it can be run again after each
upstream update (see ``gateway/UPSTREAM.md``).

Usage: ``python scripts/rebrand-panel.py [--check]``. With ``--check`` nothing is written and the
exit code is 1 when a file would change.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATEWAY = ROOT / "gateway" / "litellm"
LOCALES = GATEWAY / "ui" / "litellm-dashboard" / "src" / "i18n" / "locales"
EXTRA_FILES = (GATEWAY / "proxy" / "public_endpoints" / "provider_create_fields.json",)

# Ordered (pattern, replacement). The first rules protect special cases, the last one is generic.
RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # A past release number of the upstream is not a Pleiades release.
    (re.compile(r"LiteLLM v(\d)"), r"the gateway v\1"),
    # Pleiades has no Enterprise edition: say only that the feature is not available.
    (re.compile(r"\b([Aa]) LiteLLM Enterprise"), lambda m: ("An" if m.group(1) == "A" else "an") + " Enterprise"),  # type: ignore[arg-type,return-value]
    (re.compile(r"LiteLLM Enterprise"), "Enterprise"),
    # The capitalised form used in one label ("Litellm Model Name").
    (re.compile(r"\bLitellm\b"), "Pleiades"),
    # The name itself, except when it prefixes a database table or model (LiteLLM_SpendLogs).
    (re.compile(r"LiteLLM(?!_)"), "Pleiades"),
)


def rebrand(text: str) -> str:
    for pattern, replacement in RULES:
        text = pattern.sub(replacement, text)  # type: ignore[arg-type]
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="do not write, fail when a file would change")
    args = parser.parse_args()
    changed = 0
    for path in (*sorted(LOCALES.glob("*.json")), *EXTRA_FILES):
        original = path.read_bytes().decode("utf-8")
        updated = rebrand(original)
        if updated == original:
            continue
        changed += 1
        print(f"{'would change' if args.check else 'rebranded'}: {path.relative_to(ROOT)}")
        if not args.check:
            path.write_bytes(updated.encode("utf-8"))
    return 1 if (args.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())

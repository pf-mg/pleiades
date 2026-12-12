#!/usr/bin/env python3
"""Fail when the built panel refers to a telemetry, analytics or upstream service host.

The panel must not make the administrator's browser contact anything but the Pleiades gateway
(docs/outbound-connections.md). This scanner reads every text file of the static export (``out/``
after ``npm run build``, served under ``/ui``) and reports each reference to:

- analytics and telemetry services (PostHog, Segment, Google Analytics and Tag Manager, Mixpanel,
  Sentry, Amplitude, Hotjar, Datadog RUM, Plausible);
- the upstream project's services (its websites, documentation, model catalog, repositories,
  community chat, scheduling and form links).

Only the About screen and the license notices (``about/``, ``licenses/``) may name the upstream
repository, as part of the MIT credit. Usage: ``python scripts/scan-panel-egress.py [DIRECTORY]``;
the default is the dashboard build output. Exit code 1 when something is found, 2 when the
directory does not exist.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIRECTORY = ROOT / "gateway" / "litellm" / "ui" / "litellm-dashboard" / "out"

ALLOWED_PREFIXES: tuple[str, ...] = ("about/", "licenses/")

TELEMETRY_HOSTS: tuple[str, ...] = (
    r"[\w.-]*posthog\.com",
    r"[\w.-]*segment\.(?:io|com)",
    r"[\w.-]*google-analytics\.com",
    r"[\w.-]*googletagmanager\.com",
    r"(?:api|api-js|api-eu)\.mixpanel\.com",
    r"cdn\.mxpnl\.com",
    r"[\w.-]*sentry\.io",
    r"(?:api2?|cdn)\.amplitude\.com",
    r"[\w.-]*hotjar\.com",
    r"[\w.-]*browser-intake-datadoghq\.com",
    r"plausible\.io",
)
UPSTREAM_HOSTS: tuple[str, ...] = (
    r"[\w.-]*litellm\.ai",
    r"litellm\.vercel\.app",
    r"github\.com/BerriAI",
    r"raw\.githubusercontent\.com/BerriAI",
    r"api\.github\.com/repos/BerriAI",
    r"discord\.gg",
    r"calendly\.com",
    r"forms\.gle",
)
FORBIDDEN = re.compile(r"(?:https?:)?//(?:" + "|".join(TELEMETRY_HOSTS + UPSTREAM_HOSTS) + r")", re.IGNORECASE)

BINARY_SUFFIXES = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".woff", ".woff2", ".ttf", ".otf"}
)


@dataclass(frozen=True)
class Finding:
    path: str
    host: str

    def __str__(self) -> str:
        return f"{self.path}: refers to {self.host}"


def scan_file(path: Path, relative: str) -> Iterator[Finding]:
    if relative.startswith(ALLOWED_PREFIXES) or path.suffix.lower() in BINARY_SUFFIXES:
        return
    text = path.read_bytes().decode("utf-8", errors="replace")
    for host in sorted({match.group(0).lower() for match in FORBIDDEN.finditer(text)}):
        yield Finding(relative, host)


def scan_directory(directory: Path) -> list[Finding]:
    return [
        finding
        for path in sorted(p for p in directory.rglob("*") if p.is_file())
        for finding in scan_file(path, path.relative_to(directory).as_posix())
    ]


def main(argv: list[str]) -> int:
    directory = Path(argv[1]) if len(argv) > 1 else DEFAULT_DIRECTORY
    if not directory.is_dir():
        print(f"scan-panel-egress: {directory} is not a directory", file=sys.stderr)
        return 2
    findings = scan_directory(directory)
    for finding in findings:
        print(finding)
    print(f"scan-panel-egress: {len(findings)} finding(s) in {directory}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

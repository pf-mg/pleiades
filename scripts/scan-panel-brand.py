#!/usr/bin/env python3
"""Fail when the upstream product name or logo appears in the panel static files (Requirement 4.8).

The panel is the static export of the dashboard (``out/`` after ``npm run build``, served under
``/ui``). Only the "About" screen and the license notices may name the upstream project. This
scanner reads every file of a directory and reports:

- the upstream name as brand text (``LiteLLM`` or ``Litellm``, not followed by ``_`` because
  ``LiteLLM_<Table>`` names are database models in API payloads) and the train emoji the upstream
  uses as its mark;
- files whose name looks like an upstream logo (``litellm*.png|svg|jpg|ico|webp``);
- files whose bytes are one of the upstream logos or favicon, whatever their name.

Paths under ``about/`` and ``licenses/`` are allowed. Usage: ``python scripts/scan-panel-brand.py
[DIRECTORY]``; the default is the dashboard build output. Exit code 1 when something is found.
"""

from __future__ import annotations

import hashlib
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIRECTORY = ROOT / "gateway" / "litellm" / "ui" / "litellm-dashboard" / "out"

# Directories (relative to the scanned root) where the upstream credit and license are allowed.
ALLOWED_PREFIXES: tuple[str, ...] = ("about/", "licenses/")

BRAND_TEXT = re.compile(r"LiteLLM(?!_)|\bLitellm\b|\U0001F685")
LOGO_FILE_NAME = re.compile(r"^litellm.*\.(png|svg|jpe?g|ico|webp|gif|avif)$", re.IGNORECASE)

# SHA-256 of the upstream logos and favicon (v1.113.2), as raw bytes and with LF line endings.
UPSTREAM_LOGO_SHA256: frozenset[str] = frozenset(
    {
        "494961873b06061c00d741e41d1e7fec948ff3beba509766ffa02199f8230cb1",  # litellm_logo.png, proxy/logo.png
        "8da622855052e6240656f7793cb884806300e28972f39baf7da3a03b1c17bb3a",  # litellm_logo_dark.png
        "69eaed389008a423e98590466c98b80f4ab7ffec47f4bda53ee0db3890775ba0",  # litellm_monogram.svg
        "667d83f006ba0d8303355616cfe16d9ebd1d9d5347adb7204628b8236609c53f",  # litellm_monogram_dark.svg
        "6673e083fda706a36e32ea96d994ab58d21255a2ba1e24ae341e1ee71b6d42da",  # litellm.jpg
        "1ca8443fd2c22c0b250857cbc29907cb39fe39589b36280a08f4ff386b9299ac",  # favicon.ico
        "5903e2fcc009a17c7f518db364fafccdca23192206419966585039ffbb635df0",  # proxy/logo_monogram.png
        "ba679ea8d461db5a34508e3e7a01679ae2f7565d697f1b0f2d79849f3cc96693",  # proxy/logo_monogram_dark.png
    }
)

# Files that cannot hold text worth scanning (fonts, rasters); they are only checked by name and hash.
BINARY_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".woff", ".woff2", ".ttf", ".otf"})


@dataclass(frozen=True)
class Finding:
    path: str
    reason: str

    def __str__(self) -> str:
        return f"{self.path}: {self.reason}"


def _hashes(data: bytes) -> set[str]:
    return {hashlib.sha256(data).hexdigest(), hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()}


def _is_allowed(relative: str) -> bool:
    return relative.startswith(ALLOWED_PREFIXES)


def scan_file(path: Path, relative: str) -> Iterator[Finding]:
    if _is_allowed(relative):
        return
    if LOGO_FILE_NAME.match(path.name):
        yield Finding(relative, "file name looks like an upstream logo")
    data = path.read_bytes()
    if _hashes(data) & UPSTREAM_LOGO_SHA256:
        yield Finding(relative, "bytes are an upstream logo or favicon")
    if path.suffix.lower() in BINARY_SUFFIXES:
        return
    match = BRAND_TEXT.search(data.decode("utf-8", errors="replace"))
    if match:
        text = data.decode("utf-8", errors="replace")
        start = max(match.start() - 40, 0)
        snippet = text[start : match.end() + 40].replace("\n", " ")
        yield Finding(relative, f"upstream name in text: ...{snippet}...")


def scan_directory(directory: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        findings.extend(scan_file(path, path.relative_to(directory).as_posix()))
    return findings


def main(argv: list[str]) -> int:
    directory = Path(argv[1]) if len(argv) > 1 else DEFAULT_DIRECTORY
    if not directory.is_dir():
        print(f"scan-panel-brand: {directory} is not a directory", file=sys.stderr)
        return 2
    findings = scan_directory(directory)
    for finding in findings:
        print(finding)
    print(f"scan-panel-brand: {len(findings)} finding(s) in {directory}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

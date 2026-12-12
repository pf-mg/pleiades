"""Pleiades identity in the panel (Requirements 4.1 to 4.5 and 4.8).

The scan of the panel static files is the test of Requirement 4.8: it fails when the upstream name
or logo appears in a served file outside the About screen and the license notices. It runs on:

- the source assets of the dashboard (always);
- the build output, from ``PLEIADES_PANEL_DIR`` or ``gateway/litellm/ui/litellm-dashboard/out``;
- the files served by the image ``pleiades-gateway:1.0.0`` (when Docker and the image exist).
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI

from server.branding import API_TITLE, apply_branding

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "gateway" / "litellm" / "ui" / "litellm-dashboard"
BRAND_ASSETS = ROOT / "docs" / "brand" / "assets"
IMAGE = "pleiades-gateway:1.0.0"

_SPEC = importlib.util.spec_from_file_location("scan_panel_brand", ROOT / "scripts" / "scan-panel-brand.py")
assert _SPEC is not None and _SPEC.loader is not None
scan = importlib.util.module_from_spec(_SPEC)
sys.modules["scan_panel_brand"] = scan
_SPEC.loader.exec_module(scan)

# What an upstream logo file looks like: the bytes of one of the known hashes.
_UPSTREAM_MONOGRAM = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M0 0h24v24H0z"/></svg>'
)


def _write(root: Path, relative: str, content: str | bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def _reasons(root: Path) -> dict[str, str]:
    return {finding.path: finding.reason for finding in scan.scan_directory(root)}


class TestScanner:
    def test_clean_panel_has_no_findings(self, tmp_path: Path) -> None:
        _write(tmp_path, "index.html", "<title>Pleiades</title>")
        _write(tmp_path, "_next/static/chunks/app.js", 'const t="litellm_params";const m="LiteLLM_VerificationToken";')
        assert scan.scan_directory(tmp_path) == []

    @pytest.mark.parametrize("text", ["Welcome to LiteLLM", "Litellm Model Name", "\U0001F685 title"])
    def test_upstream_name_in_a_served_file_is_a_finding(self, tmp_path: Path, text: str) -> None:
        _write(tmp_path, "models/index.html", f"<h1>{text}</h1>")
        assert "upstream name in text" in _reasons(tmp_path)["models/index.html"]

    def test_about_and_license_notices_may_name_the_upstream(self, tmp_path: Path) -> None:
        _write(tmp_path, "about/index.html", "Based on LiteLLM, MIT License")
        _write(tmp_path, "licenses/NOTICE.txt", "Based on LiteLLM, MIT License")
        assert scan.scan_directory(tmp_path) == []

    def test_logo_file_name_is_a_finding(self, tmp_path: Path) -> None:
        _write(tmp_path, "assets/logos/litellm_logo.png", b"\x89PNG\r\n\x1a\n")
        assert _reasons(tmp_path) == {"assets/logos/litellm_logo.png": "file name looks like an upstream logo"}

    def test_upstream_logo_bytes_are_a_finding_whatever_the_name(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        import hashlib

        monkeypatch.setattr(scan, "UPSTREAM_LOGO_SHA256", frozenset({hashlib.sha256(_UPSTREAM_MONOGRAM.encode()).hexdigest()}))
        _write(tmp_path, "assets/brand.svg", _UPSTREAM_MONOGRAM)
        _write(tmp_path, "assets/other.svg", _UPSTREAM_MONOGRAM + " ")
        assert _reasons(tmp_path) == {"assets/brand.svg": "bytes are an upstream logo or favicon"}

    def test_command_line_exit_codes(self, tmp_path: Path) -> None:
        _write(tmp_path, "index.html", "LiteLLM")
        assert scan.main(["scan", str(tmp_path)]) == 1
        (tmp_path / "index.html").write_text("Pleiades")
        assert scan.main(["scan", str(tmp_path)]) == 0
        assert scan.main(["scan", str(tmp_path / "missing")]) == 2


class TestDashboardSources:
    def test_public_assets_hold_no_upstream_name_or_logo(self) -> None:
        public = DASHBOARD / "public"
        # The provider logos (OpenAI, Ollama...) stay. No file may be an upstream logo or carry the name.
        findings = [f for f in scan.scan_directory(public) if "upstream name in text" not in f.reason]
        assert findings == []

    def test_panel_logos_are_the_brand_files(self) -> None:
        panel = DASHBOARD / "public" / "assets" / "pleiades"
        names = sorted(p.name for p in panel.glob("*.svg"))
        assert names == [
            "favicon-dark.svg",
            "favicon-light.svg",
            "logo-dark.svg",
            "logo-light.svg",
            "logo-vertical-dark.svg",
            "logo-vertical-light.svg",
            "symbol-dark.svg",
            "symbol-light.svg",
        ]
        for name in names:
            assert (panel / name).read_bytes().replace(b"\r\n", b"\n") == (BRAND_ASSETS / name).read_bytes().replace(b"\r\n", b"\n"), name

    def test_fonts_are_the_brand_files(self) -> None:
        fonts = DASHBOARD / "src" / "app" / "fonts"
        for source in (BRAND_ASSETS / "fonts").iterdir():
            assert (fonts / source.name).read_bytes().replace(b"\r\n", b"\n") == source.read_bytes().replace(b"\r\n", b"\n"), source.name

    def test_no_font_comes_from_an_external_service(self) -> None:
        offenders = [
            path.relative_to(DASHBOARD).as_posix()
            for path in (DASHBOARD / "src").rglob("*.ts*")
            if ".test." not in path.name and "next/font/google" in path.read_text(encoding="utf-8", errors="replace")
        ]
        assert offenders == []

    def test_title_and_favicon_are_pleiades(self) -> None:
        layout = (DASHBOARD / "src" / "app" / "layout.tsx").read_text(encoding="utf-8")
        assert 'title: "Pleiades"' in layout
        assert "assets/pleiades/favicon-dark.svg" in layout
        assert "/get_favicon" not in layout

    def test_about_screen_reads_the_credit_from_the_notice(self) -> None:
        notice = (DASHBOARD / "public" / "licenses" / "NOTICE.txt").read_text(encoding="utf-8")
        assert "Based on LiteLLM, MIT License" in notice
        assert "Copyright (c) 2023 Berri AI" in notice
        about = (DASHBOARD / "src" / "app" / "(dashboard)" / "about" / "page.tsx").read_text(encoding="utf-8")
        assert "licenses/NOTICE.txt" in about


def _built_directory() -> Path | None:
    configured = os.environ.get("PLEIADES_PANEL_DIR")
    directory = Path(configured) if configured else DASHBOARD / "out"
    return directory if directory.is_dir() else None


@pytest.mark.skipif(_built_directory() is None, reason="panel not built (npm run build in the dashboard directory)")
def test_built_panel_has_no_upstream_name_or_logo() -> None:
    directory = _built_directory()
    assert directory is not None
    assert [str(f) for f in scan.scan_directory(directory)] == []


def _docker_image_present() -> bool:
    if shutil.which("docker") is None:
        return False
    result = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False, timeout=60)
    return result.returncode == 0


@pytest.mark.skipif(not _docker_image_present(), reason=f"image {IMAGE} not built")
def test_files_served_by_the_image_have_no_upstream_name_or_logo(tmp_path: Path) -> None:
    created = subprocess.run(["docker", "create", IMAGE], capture_output=True, text=True, check=True, timeout=120)
    container = created.stdout.strip()
    try:
        subprocess.run(["docker", "cp", f"{container}:/var/lib/litellm/ui/.", str(tmp_path)], check=True, capture_output=True, timeout=300)
    finally:
        subprocess.run(["docker", "rm", container], capture_output=True, check=False, timeout=60)
    assert (tmp_path / "index.html").is_file()
    external = re.compile(r"https?://(fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com)")
    html_with_cdn = [p.name for p in tmp_path.glob("*.html") if external.search(p.read_text(encoding="utf-8", errors="replace"))]
    assert html_with_cdn == []
    assert [str(f) for f in scan.scan_directory(tmp_path)] == []


class TestApiDocumentation:
    def test_title_and_description_are_pleiades(self) -> None:
        app = FastAPI(title="Upstream API", description="Upstream description")
        app.openapi()  # caches a schema with the old title
        apply_branding(app)
        schema = app.openapi()
        assert schema["info"]["title"] == API_TITLE == "Pleiades API"
        assert "LiteLLM" not in schema["info"]["description"]

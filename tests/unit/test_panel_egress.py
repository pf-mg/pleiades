"""The panel and the gateway open no outbound connection unless the administrator allows it.

- ``scripts/scan-panel-egress.py`` fails when the built panel refers to a telemetry, analytics or
  upstream service host. It runs on the build output (``PLEIADES_PANEL_DIR`` or
  ``gateway/litellm/ui/litellm-dashboard/out``) and on the files served by ``pleiades-gateway:1.0.0``
  when Docker and the image exist.
- ``server.egress`` turns off, before the gateway is imported, every fetch the upstream gateway makes
  on its own, and keeps any value the administrator set.
- The panel sources have no Telemetry page, no "What's new" card and no link to the upstream services.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from server.egress import OFFLINE_DEFAULTS, apply_offline_defaults

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "gateway" / "litellm" / "ui" / "litellm-dashboard"
IMAGE = "pleiades-gateway:1.0.0"

_SPEC = importlib.util.spec_from_file_location("scan_panel_egress", ROOT / "scripts" / "scan-panel-egress.py")
assert _SPEC is not None and _SPEC.loader is not None
scan = importlib.util.module_from_spec(_SPEC)
sys.modules["scan_panel_egress"] = scan
_SPEC.loader.exec_module(scan)

_LINKS_SPEC = importlib.util.spec_from_file_location("localize_panel_links", ROOT / "scripts" / "localize-panel-links.py")
assert _LINKS_SPEC is not None and _LINKS_SPEC.loader is not None
links = importlib.util.module_from_spec(_LINKS_SPEC)
sys.modules["localize_panel_links"] = links
_LINKS_SPEC.loader.exec_module(links)


def _write(root: Path, relative: str, content: str | bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


class TestScanner:
    def test_panel_that_only_talks_to_the_gateway_has_no_findings(self, tmp_path: Path) -> None:
        _write(tmp_path, "index.html", '<script src="/ui/_next/static/chunks/app.js"></script>')
        _write(tmp_path, "_next/static/chunks/app.js", 'fetch("/telemetry/ui_events");const d="https://docs.mixpanel.com";')
        assert scan.scan_directory(tmp_path) == []

    @pytest.mark.parametrize(
        "reference",
        [
            "https://us.i.posthog.com/e/",
            "//cdn.segment.com/analytics.js",
            "https://www.googletagmanager.com/gtag/js",
            "https://api-js.mixpanel.com/track",
            "https://o1.ingest.sentry.io/api/1/envelope/",
            "https://docs.litellm.ai/docs/proxy/caching",
            "https://models.litellm.ai/guardrails",
            "https://github.com/BerriAI/litellm/issues/new",
            "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json",
            "https://discord.gg/abc",
        ],
    )
    def test_telemetry_and_upstream_hosts_are_findings(self, tmp_path: Path, reference: str) -> None:
        _write(tmp_path, "_next/static/chunks/page.js", f'const u="{reference}";')
        findings = scan.scan_directory(tmp_path)
        assert [f.path for f in findings] == ["_next/static/chunks/page.js"]

    def test_about_screen_and_license_notices_may_name_the_upstream_repository(self, tmp_path: Path) -> None:
        _write(tmp_path, "about/index.html", "https://github.com/BerriAI/litellm")
        _write(tmp_path, "licenses/NOTICE.txt", "https://github.com/BerriAI/litellm")
        assert scan.scan_directory(tmp_path) == []

    def test_command_line_exit_codes(self, tmp_path: Path) -> None:
        _write(tmp_path, "index.html", "https://app.posthog.com")
        assert scan.main(["scan", str(tmp_path)]) == 1
        (tmp_path / "index.html").write_text("/ui/documentation")
        assert scan.main(["scan", str(tmp_path)]) == 0
        assert scan.main(["scan", str(tmp_path / "missing")]) == 2


class TestOfflineDefaults:
    def test_every_upstream_fetch_and_the_telemetry_are_off_by_default(self) -> None:
        environ: dict[str, str] = {}
        assert apply_offline_defaults(environ) == ()
        assert environ["LITELLM_OFFLINE_MODE"] == "true"
        assert environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"
        assert environ["LITELLM_TELEMETRY_DISABLED"] == "true"
        assert environ["LITELLM_DISABLE_LATEST_RELEASE_CHECK"] == "true"
        assert environ == dict(OFFLINE_DEFAULTS)

    def test_the_administrator_choice_wins_and_is_reported(self) -> None:
        environ = {"LITELLM_OFFLINE_MODE": "false", "UNRELATED": "x"}
        assert apply_offline_defaults(environ) == ("LITELLM_OFFLINE_MODE",)
        assert environ["LITELLM_OFFLINE_MODE"] == "false"
        assert environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"
        assert environ["UNRELATED"] == "x"

    def test_the_gateway_reads_these_switches(self, monkeypatch: pytest.MonkeyPatch) -> None:
        pytest.importorskip("litellm", reason="gateway package not installed in this environment")
        from litellm.litellm_core_utils.offline_mode import is_offline_mode
        from litellm.proxy.telemetry.settings import TelemetrySettings, env_policy

        for name, value in OFFLINE_DEFAULTS.items():
            monkeypatch.setenv(name, value)
        assert is_offline_mode()
        assert env_policy(TelemetrySettings()).locked_off


class TestDashboardSources:
    def test_no_telemetry_page_and_no_whats_new_card(self) -> None:
        dashboard = DASHBOARD / "src" / "app" / "(dashboard)"
        assert not (dashboard / "telemetry").exists()
        home = (dashboard / "home" / "_components" / "HomePage.tsx").read_text(encoding="utf-8")
        assert "whatsNew" not in home
        assert "useBlogPosts" not in home
        left_nav = (DASHBOARD / "src" / "components" / "LeftNav.tsx").read_text(encoding="utf-8")
        assert '"telemetry"' not in left_nav
        assert 'page: "documentation"' in left_nav

    def test_sources_and_texts_link_to_the_local_documentation(self) -> None:
        offenders = [
            path.relative_to(ROOT).as_posix()
            for path in links.candidate_files()
            if links.localize(path.read_bytes().decode("utf-8")) != path.read_bytes().decode("utf-8")
        ]
        assert offenders == []

    def test_link_rewrite_keeps_the_text_around_the_url(self) -> None:
        text = 'See <a href="https://docs.litellm.ai/docs/proxy/caching#redis">docs</a>, `${"https://github.com/BerriAI/litellm"}`'
        assert links.localize(text) == 'See <a href="/ui/documentation">docs</a>, `${"/ui/documentation"}`'


def _built_directory() -> Path | None:
    configured = os.environ.get("PLEIADES_PANEL_DIR")
    directory = Path(configured) if configured else DASHBOARD / "out"
    return directory if directory.is_dir() else None


@pytest.mark.skipif(_built_directory() is None, reason="panel not built (npm run build in the dashboard directory)")
def test_built_panel_refers_to_no_telemetry_or_upstream_host() -> None:
    directory = _built_directory()
    assert directory is not None
    assert [str(f) for f in scan.scan_directory(directory)] == []


def _docker_image_present() -> bool:
    if shutil.which("docker") is None:
        return False
    result = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False, timeout=60)
    return result.returncode == 0


@pytest.mark.skipif(not _docker_image_present(), reason=f"image {IMAGE} not built")
def test_files_served_by_the_image_refer_to_no_telemetry_or_upstream_host(tmp_path: Path) -> None:
    created = subprocess.run(["docker", "create", IMAGE], capture_output=True, text=True, check=True, timeout=120)
    container = created.stdout.strip()
    try:
        subprocess.run(["docker", "cp", f"{container}:/var/lib/litellm/ui/.", str(tmp_path)], check=True, capture_output=True, timeout=300)
    finally:
        subprocess.run(["docker", "rm", container], capture_output=True, check=False, timeout=60)
    assert (tmp_path / "index.html").is_file()
    assert [str(f) for f in scan.scan_directory(tmp_path)] == []

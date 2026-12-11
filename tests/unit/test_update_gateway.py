"""Unit tests for the pure helpers of scripts/update-gateway.

Validates: Requirements 3.3, 3.4
"""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "update-gateway"


def _load():
    loader = SourceFileLoader("update_gateway", str(SCRIPT))
    module = module_from_spec(spec_from_loader("update_gateway", loader))
    loader.exec_module(module)
    return module


ug = _load()

LS_REMOTE = (
    "aaa\trefs/tags/v1.113.1\n"
    "bbb\trefs/tags/v1.113.2\n"
    "ccc\trefs/tags/v1.114.0-rc.1\n"
    "ddd\trefs/tags/v1.114.0\n"
    "eee\trefs/tags/v1.114.0^{}\n"
)


def test_latest_stable_ignores_prerelease_tags_and_compares_numerically():
    tags = ug.parse_ls_remote(LS_REMOTE)
    assert ug.latest_stable(tags) == "v1.114.0"
    assert ug.latest_stable(["v1.9.0", "v1.10.0", "v1.10.0-dev.1"]) == "v1.10.0"
    assert tags["v1.114.0"] == "eee"  # peeled commit wins


def test_current_import_reads_the_real_upstream_record():
    current = ug.current_import(ug.UPSTREAM_MD.read_text(encoding="utf-8"))
    assert current is not None and ug.parse_tag(current[0]) is not None


def test_add_import_row_appends_after_the_last_row():
    md = "## Imports\n\n| D | T | C | N |\n| --- | --- | --- | --- |\n| 1 | `v1.0.0` | `abcdef0` | x |\n\n## Removed\n"
    out = ug.add_import_row(md, "2027-01-01", "v1.1.0", "1234567", "note")
    lines = out.split("\n")
    assert lines[5] == "| 2027-01-01 | `v1.1.0` | `1234567` | note |"
    assert ug.current_import(out) == ("v1.1.0", "1234567")


def test_reapply_pyproject_removes_enterprise_and_is_idempotent():
    text = (
        'proxy = [\n    "litellm-proxy-extras==1",\n    "litellm-enterprise==0.1.92",\n    "rich",\n]\n'
        "[tool.uv.sources]\nlitellm-enterprise = { workspace = true }\n"
        '[tool.uv.workspace]\nmembers = ["litellm/enterprise", "litellm/proxy-extras"]\n'
        'extend-exclude = ["litellm/enterprise", "litellm/rust"]\n'
    )
    out = ug.reapply_pyproject(text)
    assert ug.enterprise_residue(out) == []
    assert 'members = ["litellm/proxy-extras"]' in out
    assert 'extend-exclude = ["litellm/enterprise", "litellm/rust"]' in out
    assert ug.reapply_pyproject(out) == out


def test_current_gateway_pyproject_needs_no_reapply():
    text = ug.PYPROJECT.read_text(encoding="utf-8")
    assert ug.reapply_pyproject(text) == text

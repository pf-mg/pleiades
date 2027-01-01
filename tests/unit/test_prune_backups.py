"""Retention script for backup folders (scripts/prune-backups.py).

Every test works in a temporary folder with simulated modification times. Nothing outside it is touched.
"""
from __future__ import annotations

import importlib.util
import io
import os
import sys
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("prune_backups", ROOT / "scripts" / "prune-backups.py")
prune = importlib.util.module_from_spec(_SPEC)
sys.modules["prune_backups"] = prune  # dataclasses looks the module up by name
_SPEC.loader.exec_module(prune)  # type: ignore[union-attr]

NOW = 1_800_000_000.0
DAY = 86400.0


def make(folder: Path, name: str, age_days: float, content: bytes = b"x") -> Path:
    path = folder / name
    path.write_bytes(content)
    os.utime(path, (NOW - age_days * DAY, NOW - age_days * DAY))
    return path


def report(folder: Path, *, apply: bool, **kwargs) -> tuple[int, str]:
    out = io.StringIO()
    code = prune.run(folder, prune.DEFAULT_CATEGORIES, apply=apply, now=NOW, out=out, **kwargs)
    return code, out.getvalue()


def test_dry_run_deletes_nothing_and_lists_what_it_would_delete(tmp_path):
    make(tmp_path, "a-identity-map.json", 1)
    old = make(tmp_path, "b-identity-map.json", 20)
    code, text = report(tmp_path, apply=False)
    assert code == 0 and old.exists()
    assert "would-delete identity b-identity-map.json" in text
    assert "mode=DRY-RUN" in text


def test_main_without_apply_is_a_dry_run(tmp_path, capsys):
    make(tmp_path, "new.env", 1)
    old = make(tmp_path, "old.env", 400)
    assert prune.main([str(tmp_path)]) == 0
    assert old.exists()
    assert "would-delete config old.env" in capsys.readouterr().out


def test_apply_deletes_old_files_and_keeps_young_ones(tmp_path):
    young = make(tmp_path, "pleiades-new.tar.gz", 1)
    newer_old = make(tmp_path, "pleiades-mid.tar.gz", 4)
    oldest = make(tmp_path, "pleiades-old.tar.gz", 9)
    code, _ = report(tmp_path, apply=True)
    assert code == 0
    assert young.exists()
    assert not newer_old.exists() and not oldest.exists()


def test_newest_of_each_category_is_never_deleted_and_a_warning_is_given(tmp_path):
    only = make(tmp_path, "identity-map-final.json", 90)
    code, text = report(tmp_path, apply=True)
    assert code == 0 and only.exists()
    assert "warning identity-map-final.json" in text


def test_dumps_keep_the_two_newest_even_when_all_are_old(tmp_path):
    files = [make(tmp_path, f"db-{n}.dump", 100 + n) for n in range(4)]
    report(tmp_path, apply=True)
    assert [f.exists() for f in files] == [True, True, False, False]


def test_unmatched_files_and_protected_names_are_untouched(tmp_path):
    other = make(tmp_path, "notes.txt", 999)
    make(tmp_path, "db-new.dump", 1)
    make(tmp_path, "db-mid.dump", 2)
    protected = make(tmp_path, "db-keep-forever.dump", 500)
    doomed = make(tmp_path, "db-old.dump", 400)
    code, _ = report(tmp_path, apply=True, protect=["*keep-forever*"])
    assert code == 0
    assert other.exists() and protected.exists() and not doomed.exists()


def test_symbolic_links_are_not_followed_or_deleted(tmp_path):
    outside = tmp_path / "outside"
    inside = tmp_path / "backups"
    outside.mkdir()
    inside.mkdir()
    victim = make(outside, "victim.dump", 900)
    victim_dir = outside / "folder"
    victim_dir.mkdir()
    nested = make(victim_dir, "nested.dump", 900)
    make(inside, "db-new.dump", 1)
    make(inside, "db-mid.dump", 2)
    try:
        (inside / "link.dump").symlink_to(victim)
        (inside / "linked-folder").symlink_to(victim_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are not available")
    if os.utime not in os.supports_follow_symlinks:
        pytest.skip("os.utime cannot change a symbolic link here")
    os.utime(inside / "link.dump", (NOW - 900 * DAY, NOW - 900 * DAY), follow_symlinks=False)
    code, text = report(inside, apply=True, recursive=True)
    assert code == 0
    assert victim.exists() and nested.exists() and (inside / "link.dump").is_symlink()
    assert "skip-link link.dump" in text and "skip-link linked-folder" in text


@pytest.mark.skipif(os.name != "nt", reason="directory junctions exist on Windows only")
def test_directory_junctions_are_not_followed(tmp_path):
    import subprocess

    outside = tmp_path / "outside"
    inside = tmp_path / "backups"
    outside.mkdir()
    inside.mkdir()
    victim = make(outside, "victim.dump", 900)
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(inside / "junction"), str(outside)], capture_output=True)
    if made.returncode != 0:
        pytest.skip("cannot create a junction")
    code, text = report(inside, apply=True, recursive=True)
    assert code == 0 and victim.exists()
    assert "skip-link junction" in text


def test_report_has_names_and_sizes_but_never_content(tmp_path):
    make(tmp_path, "db-a.dump", 1, b"TOP-SECRET-CONTENT")
    make(tmp_path, "db-b.dump", 2, b"TOP-SECRET-CONTENT")
    make(tmp_path, "db-c.dump", 50, b"TOP-SECRET-CONTENT")
    _, text = report(tmp_path, apply=True)
    assert "TOP-SECRET-CONTENT" not in text
    assert "deleted dump db-c.dump" in text and "size=18" in text


def test_overwrite_replaces_the_bytes_without_changing_the_size(tmp_path):
    path = make(tmp_path, "x.dump", 1, b"A" * 3000)
    prune.overwrite_once(path)
    data = path.read_bytes()
    assert len(data) == 3000 and data != b"A" * 3000


def test_apply_with_overwrite_removes_the_file(tmp_path):
    make(tmp_path, "db-a.dump", 1)
    make(tmp_path, "db-b.dump", 2)
    doomed = make(tmp_path, "db-c.dump", 90, b"B" * 10)
    code, _ = report(tmp_path, apply=True, overwrite=True)
    assert code == 0 and not doomed.exists()


def test_the_log_file_is_private_and_appended(tmp_path, capsys):
    folder = tmp_path / "b"
    folder.mkdir()
    make(folder, "a.env", 1)
    log = tmp_path / "prune.log"
    assert prune.main([str(folder), "--log", str(log)]) == 0
    assert "summary" in log.read_text(encoding="utf-8")
    if os.name == "posix":
        assert (log.stat().st_mode & 0o077) == 0
    capsys.readouterr()


def test_refuses_the_home_folder_and_the_root(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    with pytest.raises(ValueError):
        prune.check_root(tmp_path)
    with pytest.raises(ValueError):
        prune.check_root(Path(tmp_path.resolve().anchor))
    with pytest.raises(ValueError):
        prune.check_root(tmp_path / "missing")


def test_overrides_change_ages_and_reject_unknown_categories():
    cats = {c.name: c for c in prune.apply_overrides(["dump=10"], ["dump=3"])}
    assert cats["dump"].max_age_days == 10 and cats["dump"].keep == 3 and cats["identity"].max_age_days == 7
    with pytest.raises(ValueError):
        prune.apply_overrides(["nothing=1"], [])
    with pytest.raises(ValueError):
        prune.apply_overrides(["dump=abc"], [])


def test_main_exit_code_is_2_for_a_bad_argument(tmp_path, capsys):
    assert prune.main([str(tmp_path), "--max-age", "nothing=1"]) == 2
    capsys.readouterr()


def test_docker_suggestion_is_text_only(capsys):
    assert prune.main(["--suggest-docker"]) == 0
    text = capsys.readouterr().out
    assert "docker image rm" in text and "tail -n +2" in text and "{{.Repository}}" in text


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.sampled_from(["identity-map", "db", "image", "cfg"]),
            st.integers(min_value=0, max_value=200),
        ),
        min_size=1,
        max_size=14,
    )
)
def test_property_the_newest_of_a_category_is_kept_and_keep_counts_hold(tmp_path_factory, entries):
    """**Validates: Requirements 28.2** (retention never removes the newest backup of a category)."""
    folder = tmp_path_factory.mktemp("prop")
    suffix = {"identity-map": ".json", "db": ".dump", "image": ".tar.gz", "cfg": ".env"}
    for index, (kind, age) in enumerate(entries):
        make(folder, f"{kind}-{index}{suffix[kind]}", age + index / 1000)  # distinct ages: no ties to break
    plan = prune.build_plan(folder, now=NOW)
    for category in prune.DEFAULT_CATEGORIES:
        members = sorted((d for d in plan.decisions if d.category == category.name), key=lambda d: d.age_days)
        if not members:
            continue
        assert members[0].action == "keep"
        kept_by_rank = [d for d in members[: max(1, category.keep)]]
        assert all(d.action == "keep" for d in kept_by_rank)
        assert all(d.age_days > category.max_age_days for d in members if d.action == "delete")

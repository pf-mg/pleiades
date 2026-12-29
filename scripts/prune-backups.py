#!/usr/bin/env python3
"""Delete old backup files from one folder, by category, age and a minimum count.

Backups that stay forever fill the disk and widen the damage of a leak. This script applies a retention policy
to a folder of backups. It uses only the standard library.

Safe by default: without ``--apply`` it only reports what it would delete (a dry run).

Categories come from the file name (first match wins), in this order:

====================  ====================================  ============  ===========
category              name pattern                          max age       keep newest
====================  ====================================  ============  ===========
``identity``          ``*identity-map*``, ``*email*``       7 days        1
``dump``              ``*.dump*``                           30 days       2
``tarball``           ``*.tar.gz``, ``*.tgz``               3 days        1
``config``            ``*.env*``, ``*compose*``,            30 days       1
                      ``*override*``
====================  ====================================  ============  ===========

A file that matches no category is never touched. The age of a file is the time since its last modification.

Rules that always hold:

* The newest file of each category is never deleted, whatever its age. When it is older than the maximum age the
  script warns, so the owner can remove it by hand once it is no longer needed.
* A file is deleted only when it is older than the maximum age of its category AND it is not among the newest
  ``keep`` files of that category.
* Symbolic links are never followed and never deleted. Directories are not entered when they are links and are never
  deleted. Only regular files that live inside the given folder are candidates.
* Names matching a ``--protect`` pattern are never deleted. They still count as kept files of their category.
* The folder itself may not be the file system root or the home folder of the user.

The log (standard output and optional ``--log`` file) has one line per decision with the path relative to the
folder, the category, the age, the size and the reason. It never has file content.

``--overwrite`` writes the file once with random bytes before it is removed. On SSDs, copy-on-write and journaling
file systems, snapshots and RAID this does NOT guarantee that the old data is unreadable; encrypting the backups is
the real protection (docs/operations.md, "Backup retention"). A file with more than one hard link is only
unlinked, never overwritten, because the overwrite would change the other names too.

``--suggest-docker`` prints commands to review for old ``previous-*`` images. The script never runs docker.

Exit codes: 0 done, 1 a deletion failed, 2 invalid arguments or folder.
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import stat
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Sequence

DAY = 86400.0
CHUNK = 1024 * 1024


@dataclass(frozen=True)
class Category:
    name: str
    patterns: tuple[str, ...]
    max_age_days: float
    keep: int


# Order matters: the first category whose pattern matches the file name wins.
DEFAULT_CATEGORIES: tuple[Category, ...] = (
    Category("identity", ("*identity-map*", "*email*"), 7, 1),
    Category("dump", ("*.dump*",), 30, 2),
    Category("tarball", ("*.tar.gz", "*.tgz"), 3, 1),
    Category("config", ("*.env*", "*compose*", "*override*"), 30, 1),
)

# Commands printed by --suggest-docker. Images are listed newest first, the newest ``previous-*`` tags are kept, and
# the rest become ``docker image rm`` lines to review. Nothing is executed.
DOCKER_SUGGESTION = """\
# Images tagged previous-* (rollback copies). Review, then run the lines you agree with.
# 1. What exists (newest first):
docker image ls --format '{{{{.CreatedAt}}}}|{{{{.Repository}}}}:{{{{.Tag}}}}|{{{{.Size}}}}' | grep ':previous-' | sort -r
# 2. Removal commands for all but the newest {keep} (printed, not executed):
docker image ls --format '{{{{.CreatedAt}}}}|{{{{.Repository}}}}:{{{{.Tag}}}}' | grep ':previous-' | sort -r \\
  | tail -n +{skip} | cut -d'|' -f2 | sed 's/^/docker image rm /'
"""


@dataclass
class Decision:
    path: Path
    relative: str
    category: str
    age_days: float
    size: int
    action: str  # "delete" or "keep"
    reason: str


@dataclass
class Plan:
    decisions: list[Decision] = field(default_factory=list)
    skipped_links: list[str] = field(default_factory=list)
    unmatched: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def to_delete(self) -> list[Decision]:
        return [d for d in self.decisions if d.action == "delete"]


def categorize(name: str, categories: Sequence[Category]) -> Optional[Category]:
    lowered = name.lower()
    for category in categories:
        if any(fnmatch.fnmatchcase(lowered, pattern) for pattern in category.patterns):
            return category
    return None


def _is_protected(relative: str, name: str, protect: Sequence[str]) -> bool:
    lowered_rel, lowered_name = relative.lower(), name.lower()
    return any(
        fnmatch.fnmatchcase(lowered_name, p.lower()) or fnmatch.fnmatchcase(lowered_rel, p.lower()) for p in protect
    )


def check_root(root: Path) -> Path:
    """The resolved folder, or ``ValueError`` when it is missing, not a folder or too broad to prune."""
    if not root.exists() or not root.is_dir():
        raise ValueError(f"not a folder: {root}")
    resolved = root.resolve()
    if resolved == Path(resolved.anchor):
        raise ValueError("refusing to prune the file system root")
    if resolved == Path.home().resolve():
        raise ValueError("refusing to prune the home folder; give the backup folder inside it")
    return resolved


def _is_link(path: Path) -> bool:
    """A symbolic link, or a directory junction on Windows (Python 3.12+ can tell)."""
    isjunction = getattr(os.path, "isjunction", None)
    return path.is_symlink() or bool(isjunction and isjunction(path))


def _walk_files(root: Path, recursive: bool, plan: Plan) -> Iterable[Path]:
    """Regular files under ``root``. Links are listed in the plan and never followed."""
    for current, dirs, files in os.walk(root, followlinks=False):
        here = Path(current)
        kept_dirs = []
        for name in dirs:
            if _is_link(here / name):
                plan.skipped_links.append(str((here / name).relative_to(root)))
            elif recursive:
                kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in files:
            yield here / name


def build_plan(
    root: Path,
    categories: Sequence[Category] = DEFAULT_CATEGORIES,
    *,
    now: Optional[float] = None,
    protect: Sequence[str] = (),
    recursive: bool = False,
) -> Plan:
    """Decide for every file of ``root`` whether to delete or keep it. Touches nothing."""
    root = check_root(root)
    now = time.time() if now is None else now
    plan = Plan()
    by_category: dict[str, list[tuple[float, Path, int]]] = {c.name: [] for c in categories}
    for path in _walk_files(root, recursive, plan):
        relative = str(path.relative_to(root))
        try:
            info = path.lstat()
        except OSError:
            continue
        if stat.S_ISLNK(info.st_mode):
            plan.skipped_links.append(relative)
            continue
        if not stat.S_ISREG(info.st_mode):
            continue
        category = categorize(path.name, categories)
        if category is None:
            plan.unmatched += 1
            continue
        by_category[category.name].append((info.st_mtime, path, info.st_size))
    for category in categories:
        files = sorted(by_category[category.name], key=lambda item: (item[0], str(item[1])), reverse=True)
        keep = max(1, category.keep)  # the newest file is never deleted
        for index, (mtime, path, size) in enumerate(files):
            relative = str(path.relative_to(root))
            age = max(0.0, (now - mtime) / DAY)
            if index < keep:
                action, reason = "keep", f"one of the {keep} newest {category.name} file(s)"
                if age > category.max_age_days and index == 0:
                    plan.warnings.append(
                        f"{relative}: newest {category.name} file is {age:.1f} days old (limit {category.max_age_days:g}) "
                        "and was kept; remove it by hand when it is no longer needed"
                    )
            elif _is_protected(relative, path.name, protect):
                action, reason = "keep", "protected by pattern"
            elif age <= category.max_age_days:
                action, reason = "keep", f"younger than {category.max_age_days:g} days"
            else:
                action, reason = "delete", f"older than {category.max_age_days:g} days"
            plan.decisions.append(Decision(path, relative, category.name, age, size, action, reason))
    plan.decisions.sort(key=lambda d: (d.category, d.relative))
    return plan


def overwrite_once(path: Path) -> None:
    """Write random bytes over the whole file, flush to disk. Never follows a link."""
    flags = os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        remaining = os.fstat(fd).st_size
        while remaining > 0:
            step = min(CHUNK, remaining)
            os.write(fd, os.urandom(step))
            remaining -= step
        os.fsync(fd)
    finally:
        os.close(fd)


def delete_file(decision: Decision, *, overwrite: bool) -> str:
    """Delete one file after checking it is still a regular file. Returns what happened, never raises on I/O."""
    path = decision.path
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            return "skipped-not-a-regular-file"
        if overwrite and info.st_nlink == 1:
            overwrite_once(path)
        path.unlink()  # several hard links: no overwrite, it would change the other names too
    except OSError as exc:
        return f"error-{exc.__class__.__name__}"
    return "deleted-not-overwritten" if overwrite and info.st_nlink > 1 else "deleted"


def _line(stamp: str, status: str, d: Decision) -> str:
    return f"{stamp} {status} {d.category} {d.relative} age={d.age_days:.1f}d size={d.size} reason={d.reason}"


def run(
    root: Path,
    categories: Sequence[Category],
    *,
    apply: bool,
    overwrite: bool = False,
    protect: Sequence[str] = (),
    recursive: bool = False,
    now: Optional[float] = None,
    out=None,
) -> int:
    """Plan, report and (with ``apply``) delete. Returns the exit code."""
    out = sys.stdout if out is None else out
    plan = build_plan(root, categories, now=now, protect=protect, recursive=recursive)
    stamp = datetime.fromtimestamp(time.time() if now is None else now, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    mode = "APPLY" if apply else "DRY-RUN"
    print(f"{stamp} mode={mode} folder={check_root(root)}", file=out)
    failures = 0
    freed = 0
    for decision in plan.decisions:
        if decision.action == "keep":
            print(_line(stamp, "keep", decision), file=out)
        elif not apply:
            print(_line(stamp, "would-delete", decision), file=out)
            freed += decision.size
        else:
            result = delete_file(decision, overwrite=overwrite)
            if result.startswith("deleted"):
                freed += decision.size
            else:
                failures += 1
            print(_line(stamp, result, decision), file=out)
    for link in plan.skipped_links:
        print(f"{stamp} skip-link {link}", file=out)
    for warning in plan.warnings:
        print(f"{stamp} warning {warning}", file=out)
    verb = "freed" if apply else "would free"
    print(
        f"{stamp} summary {verb}={freed} bytes, files={len(plan.to_delete)}, "
        f"unmatched={plan.unmatched}, links-skipped={len(plan.skipped_links)}, failures={failures}",
        file=out,
    )
    return 1 if failures else 0


def _pairs(values: Sequence[str], flag: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for value in values:
        name, sep, number = value.partition("=")
        if not sep:
            raise ValueError(f"{flag} expects CATEGORY=NUMBER, got {value!r}")
        try:
            out[name.strip().lower()] = float(number)
        except ValueError as exc:
            raise ValueError(f"{flag} {value!r}: not a number") from exc
    return out


def apply_overrides(max_age: Sequence[str], keep: Sequence[str]) -> tuple[Category, ...]:
    """The default categories with ``--max-age NAME=DAYS`` and ``--keep NAME=COUNT`` applied."""
    ages, counts = _pairs(max_age, "--max-age"), _pairs(keep, "--keep")
    known = {c.name for c in DEFAULT_CATEGORIES}
    for name in (*ages, *counts):
        if name not in known:
            raise ValueError(f"unknown category {name!r}; choose from {', '.join(sorted(known))}")
    result = []
    for c in DEFAULT_CATEGORIES:
        days = ages.get(c.name, c.max_age_days)
        count = counts.get(c.name, c.keep)
        if days < 0 or count < 0 or count != int(count):
            raise ValueError(f"{c.name}: age must be 0 or more and keep a whole number of 0 or more")
        result.append(Category(c.name, c.patterns, days, int(count)))
    return tuple(result)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Delete old backups by category, age and minimum count. Dry run unless --apply is given.",
        epilog="Defaults: identity 7 days, dump 30 days (keep 2), tarball 3 days, config 30 days. "
        "The newest file of each category is always kept.",
    )
    parser.add_argument("folder", nargs="?", type=Path, help="folder with the backups")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="only report (the default)")
    mode.add_argument("--apply", action="store_true", help="delete the files the dry run lists")
    parser.add_argument("--max-age", action="append", default=[], metavar="CATEGORY=DAYS", help="override a maximum age")
    parser.add_argument("--keep", action="append", default=[], metavar="CATEGORY=COUNT", help="newest files always kept")
    parser.add_argument("--protect", action="append", default=[], metavar="PATTERN", help="never delete names matching it")
    parser.add_argument("--recursive", action="store_true", help="also look in sub-folders (links are never followed)")
    parser.add_argument("--overwrite", action="store_true", help="overwrite each file once before deleting it")
    parser.add_argument("--log", type=Path, metavar="FILE", help="also append the report to this file (mode 0600)")
    parser.add_argument("--suggest-docker", action="store_true",
                        help="print commands to review for old previous-* images; runs nothing")
    parser.add_argument("--docker-keep", type=int, default=1, metavar="N", help="newest previous-* images to keep (default 1)")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.suggest_docker:
        keep = max(0, args.docker_keep)
        print(DOCKER_SUGGESTION.format(keep=keep, skip=keep + 1), end="")
        if args.folder is None:
            return 0
    if args.folder is None:
        parser.error("the folder is required")
    try:
        categories = apply_overrides(args.max_age, args.keep)
        check_root(args.folder)
    except ValueError as exc:
        print(f"prune-backups: {exc}", file=sys.stderr)
        return 2
    out = sys.stdout
    log_handle = None
    try:
        if args.log:
            fd = os.open(args.log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            log_handle = os.fdopen(fd, "a", encoding="utf-8")
            out = _Tee(sys.stdout, log_handle)
        return run(
            args.folder,
            categories,
            apply=args.apply,
            overwrite=args.overwrite,
            protect=args.protect,
            recursive=args.recursive,
            out=out,
        )
    finally:
        if log_handle:
            log_handle.close()


class _Tee:
    def __init__(self, *streams) -> None:
        self._streams = streams

    def write(self, text: str) -> int:
        for stream in self._streams:
            stream.write(text)
        return len(text)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()


if __name__ == "__main__":
    sys.exit(main())

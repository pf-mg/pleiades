#!/usr/bin/env python3
"""List (and optionally uninstall) project dependencies from the global Python.

Default mode is a dry run: it only prints what would be removed and what would
be kept. Uninstalling requires the explicit --uninstall flag plus a typed
confirmation (or --yes to skip the prompt).

Rules:
  * Roots are the packages in the project requirements files, minus
    pytest and pytest-asyncio (which are always kept, with their dependencies).
  * Only packages installed in the user site (pip install --user) are
    candidates. Packages in the interpreter's own site-packages are never touched.
  * A candidate is removed only if every package that requires it is also a
    candidate. Anything required by a package outside the candidate set is kept
    and reported.
"""

from __future__ import annotations

import argparse
import re
import shutil
import site
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS_FILES = [
    "pleiades-server/requirements.txt",
    "pleiades-server/requirements-dev.txt",
    "pleiades-worker/requirements.txt",
    "pleiades-worker/requirements-dev.txt",
]
KEEP_ROOTS = {"pytest", "pytest-asyncio"}


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirements(path: Path, seen: set[Path] | None = None) -> set[str]:
    """Return normalized distribution names from a requirements file."""
    seen = seen if seen is not None else set()
    path = path.resolve()
    if path in seen or not path.is_file():
        return set()
    seen.add(path)
    names: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith(("-r ", "--requirement ")):
            names |= parse_requirements(path.parent / line.split(None, 1)[1].strip(), seen)
            continue
        if line.startswith("-"):
            continue
        match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
        if match:
            names.add(normalize(match.group(0)))
    return names


def run_pip(*args: str) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "pip", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"pip {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def installed_packages() -> dict[str, dict]:
    """Map normalized name -> {name, version, location, requires, required_by}."""
    import json

    names = [p["name"] for p in json.loads(run_pip("list", "--format=json"))]
    packages: dict[str, dict] = {}
    if not names:
        return packages
    output = run_pip("show", *names)
    for block in re.split(r"^---\s*$", output, flags=re.MULTILINE):
        fields: dict[str, str] = {}
        for line in block.strip().splitlines():
            if ": " in line:
                key, value = line.split(": ", 1)
                fields[key.strip()] = value.strip()
            elif line.endswith(":"):
                fields[line[:-1].strip()] = ""
        if "Name" not in fields:
            continue

        def split(value: str) -> set[str]:
            return {normalize(v.strip()) for v in value.split(",") if v.strip()}

        packages[normalize(fields["Name"])] = {
            "name": fields["Name"],
            "version": fields.get("Version", "?"),
            "location": fields.get("Location", ""),
            "requires": split(fields.get("Requires", "")),
            "required_by": split(fields.get("Required-by", "")),
        }
    return packages


def closure(roots: set[str], packages: dict[str, dict]) -> set[str]:
    result: set[str] = set()
    stack = [r for r in roots if r in packages]
    while stack:
        current = stack.pop()
        if current in result:
            continue
        result.add(current)
        stack.extend(d for d in packages[current]["requires"] if d in packages)
    return result


def is_user_site(location: str) -> bool:
    user_site = site.getusersitepackages()
    return bool(location) and Path(location).resolve() == Path(user_site).resolve()


def plan(packages: dict[str, dict], roots: set[str]):
    protected = closure(KEEP_ROOTS, packages)
    candidates = {
        n
        for n in closure(roots, packages)
        if n not in protected and is_user_site(packages[n]["location"])
    }
    kept: dict[str, str] = {}  # name -> reason
    changed = True
    while changed:
        changed = False
        for name in sorted(candidates):
            outside = packages[name]["required_by"] - candidates
            if outside:
                candidates.discard(name)
                kept[name] = "required by " + ", ".join(sorted(outside))
                changed = True
    for name in sorted(closure(roots, packages) - candidates - set(kept)):
        if name in protected:
            who = packages[name]["required_by"] & protected
            kept[name] = "protected (pytest / pytest-asyncio" + (
                f"; required by {', '.join(sorted(who))})" if who else ")"
            )
        elif not is_user_site(packages[name]["location"]):
            kept[name] = "not in user site (not touched)"
    for name in KEEP_ROOTS:
        if name in packages:
            kept.setdefault(name, "explicitly kept")
    return sorted(candidates), kept


def fmt(packages: dict[str, dict], name: str) -> str:
    return f"{packages[name]['name']}=={packages[name]['version']}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--uninstall", action="store_true", help="uninstall after confirmation (default: list only)")
    parser.add_argument("--yes", action="store_true", help="skip the typed confirmation (requires --uninstall)")
    args = parser.parse_args()
    if args.yes and not args.uninstall:
        parser.error("--yes requires --uninstall")

    print(f"Interpreter : {sys.executable} (Python {sys.version.split()[0]})")
    print(f"User site   : {site.getusersitepackages()}")
    on_path = shutil.which("python")
    if on_path and Path(on_path).resolve() != Path(sys.executable).resolve():
        print(f"WARNING: 'python' on PATH is {on_path}, which differs from this interpreter.")

    roots: set[str] = set()
    for rel in REQUIREMENTS_FILES:
        roots |= parse_requirements(REPO_ROOT / rel)
    roots -= KEEP_ROOTS
    print(f"Project requirements (excluding pytest, pytest-asyncio): {', '.join(sorted(roots))}\n")

    packages = installed_packages()
    candidates, kept = plan(packages, roots)

    print("Would uninstall:" if candidates else "Nothing to uninstall.")
    for name in candidates:
        print(f"  - {fmt(packages, name)}")
    if kept:
        print("\nKept:")
        for name, reason in sorted(kept.items()):
            if name in packages:
                print(f"  - {fmt(packages, name)}: {reason}")
    missing = sorted(r for r in roots if r not in packages)
    if missing:
        print(f"\nNot installed (nothing to do): {', '.join(missing)}")

    if not args.uninstall:
        print("\nDry run only. Re-run with --uninstall to remove the packages above.")
        return 0
    if not candidates:
        return 0
    if not args.yes:
        answer = input("\nType 'yes' to uninstall the packages listed above: ").strip().lower()
        if answer != "yes":
            print("Aborted. Nothing was uninstalled.")
            return 1
    run = subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", *[packages[n]["name"] for n in candidates]], check=False)
    return run.returncode


if __name__ == "__main__":
    sys.exit(main())

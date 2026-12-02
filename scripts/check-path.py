#!/usr/bin/env python3
"""Check the `python` resolved from PATH and the user Scripts directory.

Reports:
  * the executable and version that the command `python` resolves to;
  * whether `py` and `python` are the same interpreter;
  * whether USER_SCRIPTS_DIR is present in the user PATH (registry) and in the
    current process PATH, using normalized path comparison.

If the directory is missing from the user PATH, the script asks for explicit
confirmation before changing anything. The change is made only to the user PATH
(HKCU\\Environment), preserving the existing value and its registry type. It
never uses `setx`, which truncates values longer than 1024 characters and
merges the system PATH into the user PATH. If the Operator declines, the manual
instruction is printed.

Usage:
    python scripts/check-path.py                 # check, then ask before fixing
    python scripts/check-path.py --check-only    # never modifies anything
"""

from __future__ import annotations

import argparse
import ntpath
import os
import shutil
import subprocess
import sys

USER_SCRIPTS_DIR = r"C:\Users\Nilson\AppData\Roaming\Python\Python315\Scripts"
EXPECTED_VERSION_PREFIX = "3.15"


def normalize(path: str) -> str:
    """Normalize a Windows path for comparison (case, slashes, trailing slash, env vars)."""
    expanded = os.path.expandvars(path.strip().strip('"'))
    return ntpath.normcase(ntpath.normpath(expanded)).rstrip("\\")


def split_path(value: str) -> list[str]:
    return [p for p in value.split(";") if p.strip()]


def contains_dir(path_value: str, directory: str) -> bool:
    target = normalize(directory)
    return any(normalize(entry) == target for entry in split_path(path_value))


def read_user_path() -> tuple[str, int] | None:
    """Return (value, registry type) of HKCU\\Environment\\Path, or None if unavailable."""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, reg_type = winreg.QueryValueEx(key, "Path")
            return value, reg_type
    except FileNotFoundError:
        return "", 2  # REG_EXPAND_SZ


def write_user_path(new_value: str, reg_type: int) -> None:
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE
    ) as key:
        winreg.SetValueEx(key, "Path", 0, reg_type, new_value)
    broadcast_environment_change()


def broadcast_environment_change() -> None:
    """Tell running applications that the environment changed (best effort)."""
    try:
        import ctypes

        HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG = 0xFFFF, 0x001A, 0x0002
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 5000, None
        )
    except Exception:
        pass


def run(cmd: list[str]) -> str | None:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return (result.stdout or result.stderr).strip()


def interpreter_info(command: list[str]) -> tuple[str | None, str | None]:
    """Return (sys.executable, version) for an interpreter launcher command."""
    out = run(command + ["-c", "import sys; print(sys.executable); print(sys.version.split()[0])"])
    if not out:
        return None, None
    lines = out.splitlines()
    if len(lines) < 2:
        return None, None
    return lines[0].strip(), lines[1].strip()


def report_python() -> bool:
    """Report `python` and compare with `py`. Return True if interpreter is as expected."""
    resolved = shutil.which("python")
    print("== python ==")
    if not resolved:
        print("`python` was not found on PATH.")
        return False
    exe, version = interpreter_info([resolved])
    print(f"Resolved path : {resolved}")
    print(f"Executable    : {exe or 'unknown'}")
    print(f"Version       : {version or 'unknown'}")

    py_launcher = shutil.which("py")
    if py_launcher:
        py_exe, py_version = interpreter_info([py_launcher])
        print(f"`py` resolves : {py_exe or 'unknown'} (version {py_version or 'unknown'})")
        if exe and py_exe:
            same = normalize(exe) == normalize(py_exe)
            print(f"`py` and `python` are the same interpreter: {'yes' if same else 'NO'}")
    else:
        print("`py` launcher not found on PATH.")

    if version and not version.startswith(EXPECTED_VERSION_PREFIX):
        print(
            f"WARNING: unexpected interpreter. Resolved: {exe or resolved} "
            f"(version {version}); expected a Python {EXPECTED_VERSION_PREFIX}.x interpreter."
        )
        return False
    return True


def manual_instruction() -> str:
    return (
        "Manual instruction: open 'Edit environment variables for your account' "
        "(Win+R, then run `rundll32 sysdm.cpl,EditEnvironmentVariables`), select 'Path' "
        f"under User variables, click Edit > New, add:\n    {USER_SCRIPTS_DIR}\n"
        "then restart your terminals."
    )


def confirm(question: str) -> bool:
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        answer = input(f"{question} [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def check_scripts_dir(check_only: bool, assume_yes: bool = False) -> None:
    print("\n== Scripts directory ==")
    print(f"Directory: {USER_SCRIPTS_DIR}")
    print(f"Exists on disk: {'yes' if os.path.isdir(USER_SCRIPTS_DIR) else 'no'}")

    process_has = contains_dir(os.environ.get("PATH", ""), USER_SCRIPTS_DIR)
    print(f"In current process PATH: {'yes' if process_has else 'no'}")

    user = read_user_path()
    if user is None:
        print("User PATH (registry) unavailable on this platform.")
        return
    user_value, reg_type = user
    user_has = contains_dir(user_value, USER_SCRIPTS_DIR)
    print(f"In user PATH (HKCU\\Environment): {'yes' if user_has else 'no'}")

    if user_has:
        return
    if check_only:
        print("Check-only mode: no changes made.")
        print(manual_instruction())
        return

    print("\nThe directory is missing from the user PATH.")
    print("Only the user PATH will be changed (existing value preserved, no `setx`).")
    if assume_yes or confirm("Add it to the user PATH now?"):
        entries = split_path(user_value)
        entries.append(USER_SCRIPTS_DIR)
        write_user_path(";".join(entries), reg_type)
        print("Added to the user PATH. Restart your terminals to pick it up.")
    else:
        print("Not changed.")
        print(manual_instruction())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--check-only", action="store_true", help="only report; never modify the PATH"
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="skip the interactive prompt (explicit Operator confirmation already given)",
    )
    args = parser.parse_args()

    python_ok = report_python()
    check_scripts_dir(args.check_only, args.yes)
    return 0 if python_ok else 1


if __name__ == "__main__":
    sys.exit(main())

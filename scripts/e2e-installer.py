#!/usr/bin/env python3
"""End-to-end test of the one-command worker installers.

A Platform_CA and a server certificate are generated at run
time with ``scripts/platform-ca.py`` in a temporary store (deleted at the end, never committed). A local
HTTPS server serves ``/install.ps1`` and ``/install.sh`` (rendered by ``server.workers.install.render_installer``),
``/platform-ca.crt``, ``/trust-bundle.pem``, ``/worker-bundles/manifest.json`` and a small STUB bundle per
platform. The stub is built here: its "python" is a stub CLI (a ``sh`` script on Linux, a tiny C# console
program named ``pleiades-worker.exe`` on Windows) that records its arguments and registers only the one-time
code generated for this run. No 50 MB bundle and no real Gateway are involved.

Cases (in this order, each one on the state the previous one left):

* corrupted: the bundle bytes differ from the manifest checksum, the installer aborts, nothing is installed (9.6).
* wrong-code: the code is refused, no registration and no service/task is created (9.7, 9.10).
* fresh: bundle downloaded from the Gateway only, code from ``PLEIADES_CODE``, registered with the machine
  name, service/task created, runtime hint shown (9.1, 9.5, 9.9, 9.12, 9.13, 9.14).
* update: a second run keeps the registration and asks no code (9.11).
* uninstall: service and files removed, registration kept (9.15).
* every output is scanned: neither the code nor the token may appear in it (9.16).

Platforms (each is skipped cleanly when it cannot run):

* ``windows-ps5`` (powershell.exe) and ``windows-pwsh`` (pwsh). The installer runs with ``LOCALAPPDATA`` pointing
  to a temporary folder, so the app dir and the state dir are test-only. The scheduled task name
  ``pleiades-worker`` is fixed by the installer, so these cases are SKIPPED when a task with that name already
  exists, unless ``--swap-task`` is given: the existing task is exported first, stopped, and put back (and
  started again if it was running) at the end. The test CA enters ``CurrentUser\\Root`` (a confirmation dialog
  is answered by posting to the test process only) and is removed at the end.
* ``linux``: a Debian container (docker) with a stub ``systemctl``; the rendered one-line command
  (``curl --pinnedpubkey ... | bash``) is used. The container is removed at the end.

Run: ``.venv\\Scripts\\python.exe scripts/e2e-installer.py [--only linux|windows-ps5,windows-pwsh] [--swap-task]``.
Exit code 0 when every case that ran passed (skips are not failures), 1 otherwise.
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import importlib.util
import io
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TASK_NAME = "pleiades-worker"
CASE_TIMEOUT = 240
DOCKER_HOST_NAME = "host.docker.internal"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


boot = _load(ROOT / "scripts" / "e2e-bootstrap.py", "e2e_bootstrap_helpers")
bundler = _load(ROOT / "scripts" / "build-worker-bundle.py", "build_worker_bundle_helpers")


# ---------------------------------------------------------------------------------------------------
# Stub bundles
# ---------------------------------------------------------------------------------------------------


@dataclass
class Secrets:
    good_code: str = field(default_factory=lambda: "pld_rc_" + secrets.token_urlsafe(18))
    wrong_code: str = field(default_factory=lambda: "pld_rc_" + secrets.token_urlsafe(18))
    token: str = field(default_factory=lambda: "pld_wk_" + secrets.token_urlsafe(24))

    def leaked_in(self, text: str) -> list[str]:
        return [n for n, v in (("good code", self.good_code), ("wrong code", self.wrong_code),
                               ("token", self.token)) if v in text]


_LINUX_STUB = """#!/bin/sh
# Stub CLI: records the arguments (never the environment) and registers only the run's one-time code.
umask 000
echo "$*" >> "${PLEIADES_STUB_LOG:-/tmp/pleiades-stub.log}"
[ "${1-}" = "-m" ] && [ "${2-}" = "cli" ] || exit 2
shift 2
home="${PLEIADES_WORKER_HOME:-/tmp/pleiades-stub-home}"
case "${1-}" in
register)
    code="${PLEIADES_CODE:-${PLEIADES_REGISTRATION_CODE:-}}"
    if [ "$code" = "@CODE@" ]; then
        mkdir -p "$home"; printf '%s' '@TOKEN@' > "$home/worker.token"; chmod 600 "$home/worker.token"
        echo "Registered this machine."; exit 0
    fi
    echo "error: the Gateway refused the registration code." >&2; exit 1 ;;
uninstall) shift; [ "${1-}" = "--keep-state" ] || rm -rf "$home"; echo "Service removed."; exit 0 ;;
unregister) rm -f "$home/worker.token"; exit 0 ;;
*) exit 0 ;;
esac
"""

_WINDOWS_STUB = """using System;
using System.IO;
class Stub {
  static int Main(string[] a) {
    string log = Environment.GetEnvironmentVariable("PLEIADES_STUB_LOG");
    if (!string.IsNullOrEmpty(log)) File.AppendAllText(log, string.Join(" ", a) + "\\n");
    if (a.Length < 3 || a[0] != "-m" || a[1] != "cli") return 2;
    string home = Environment.GetEnvironmentVariable("PLEIADES_WORKER_HOME");
    if (a[2] == "register") {
      string code = Environment.GetEnvironmentVariable("PLEIADES_CODE");
      if (code == "@CODE@" && !string.IsNullOrEmpty(home)) {
        Directory.CreateDirectory(home);
        File.WriteAllText(Path.Combine(home, "worker.token"), "@TOKEN@");
        Console.WriteLine("Registered this machine.");
        return 0;
      }
      Console.Error.WriteLine("error: the Gateway refused the registration code.");
      return 1;
    }
    if (a[2] == "uninstall") {
      bool keep = a.Length > 3 && a[3] == "--keep-state";
      if (!keep && !string.IsNullOrEmpty(home) && Directory.Exists(home)) Directory.Delete(home, true);
      Console.WriteLine("Service removed.");
      return 0;
    }
    if (a[2] == "unregister") {
      if (!string.IsNullOrEmpty(home)) File.Delete(Path.Combine(home, "worker.token"));
      return 0;
    }
    return 0;
  }
}
"""


def build_linux_bundle(sec: Secrets, version: str) -> tuple[str, bytes]:
    body = _LINUX_STUB.replace("@CODE@", sec.good_code).replace("@TOKEN@", sec.token).encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        info = tarfile.TarInfo("python/bin/python3")
        info.size, info.mode = len(body), 0o755
        archive.addfile(info, io.BytesIO(body))
    return f"pleiades-worker-{version}-linux-x64.tar.gz", buffer.getvalue()


def build_windows_bundle(sec: Secrets, version: str, tmp: Path) -> tuple[str, bytes] | str:
    """The stub exe compiled with Add-Type in Windows PowerShell. Returns a reason when it cannot be built."""
    source = tmp / "stub.cs"
    exe = tmp / "pleiades-worker.exe"
    source.write_text(_WINDOWS_STUB.replace("@CODE@", sec.good_code).replace("@TOKEN@", sec.token), "utf-8")
    ps = shutil.which("powershell.exe")
    if not ps:
        return "powershell.exe not found (needed to compile the stub)"
    done = subprocess.run(
        [ps, "-NoProfile", "-Command",
         f"Add-Type -Path '{source}' -OutputType ConsoleApplication -OutputAssembly '{exe}'"],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120,
    )
    if done.returncode != 0 or not exe.is_file():
        return "cannot compile the stub exe: " + (done.stdout + done.stderr).strip()[-200:]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(exe, "python/pleiades-worker.exe")
    return f"pleiades-worker-{version}-windows-x64.zip", buffer.getvalue()


# ---------------------------------------------------------------------------------------------------
# HTTPS server
# ---------------------------------------------------------------------------------------------------


class InstallerServer:
    """Serves the files of the worker port. ``corrupt`` flips one byte of every bundle download."""

    def __init__(self, pki, bind: str, bundles: dict[str, bytes]) -> None:
        from server.workers.install import render_installer  # noqa: PLC0415

        self.corrupt = False
        self.requests: list[str] = []
        self._lock = threading.Lock()
        manifest = json.dumps(bundler.build_manifest("0.0.0-e2e", bundles)).encode()
        scripts = {
            "/install.ps1": (ROOT / "worker" / "install" / "templates" / "install.ps1").read_text("utf-8"),
            "/install.sh": (ROOT / "worker" / "install" / "install.sh").read_text("utf-8"),
        }
        files = {"/platform-ca.crt": pki.folder / "platform-ca.crt", "/trust-bundle.pem": pki.folder / "trust-bundle.pem"}
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                with server._lock:
                    server.requests.append(self.path)
                if self.path in files:
                    body = files[self.path].read_bytes()
                elif self.path in scripts:
                    origin = "https://" + self.headers.get("Host", "")
                    body = render_installer(scripts[self.path], origin, pki.fingerprint, pki.pin).encode()
                elif self.path == "/worker-bundles/manifest.json":
                    body = manifest
                elif self.path.startswith("/worker-bundles/") and self.path.rsplit("/", 1)[1] in bundles:
                    body = bundles[self.path.rsplit("/", 1)[1]]
                    if server.corrupt:
                        body = bytes([body[0] ^ 0xFF]) + body[1:]
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args) -> None:
                return

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(pki.folder / "server.crt", pki.folder / "server.key")
        self._httpd = http.server.ThreadingHTTPServer((bind, 0), Handler)
        self._httpd.socket = context.wrap_socket(self._httpd.socket, server_side=True)
        self._httpd.handle_error = lambda _request, _address: None
        self.port = self._httpd.server_address[1]
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


# ---------------------------------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------------------------------


@dataclass
class Report:
    results: list[tuple[str, str, str]] = field(default_factory=list)
    outputs: list[tuple[str, str]] = field(default_factory=list)  # (case, text) scanned for secrets

    def record(self, name: str, status: str, detail: str = "") -> None:
        self.results.append((name, status, detail))
        print(f"[{status}] {name}" + (f" - {detail}" if detail else ""), flush=True)

    def check(self, name: str, checks: list[tuple[str, bool]], output: str, sec: Secrets) -> None:
        self.outputs.append((name, output))
        checks = [*checks, ("neither the code nor the token in the output", not sec.leaked_in(output))]
        failed = [label for label, ok in checks if not ok]
        if failed:
            tail = output.strip().splitlines()[-8:]
            self.record(name, "FAIL", "; ".join(failed) + ("\n    " + "\n    ".join(tail) if tail else ""))
        else:
            self.record(name, "PASS")


# ---------------------------------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------------------------------


def ps_capture(exe: str, script: str) -> str:
    return subprocess.run([exe, "-NoProfile", "-Command", script], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=90).stdout.strip()


def task_state(exe: str) -> str:
    return ps_capture(exe, f"$t=Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue;"
                           "if($t){'present'}else{'absent'}")


def remove_task(exe: str) -> None:
    ps_capture(exe, f"Stop-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue;"
                    f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false -ErrorAction SilentlyContinue")


def windows_cases(rep: Report, sec: Secrets, pki, server, tmp: Path, label: str, exe: str, swap: bool) -> None:
    names = ("corrupted", "wrong-code", "fresh", "update", "uninstall")
    existing = task_state("powershell.exe") == "present"
    if existing and not swap:
        for case in names:
            rep.record(f"{label}/{case}", "SKIP",
                       f"a scheduled task '{TASK_NAME}' already exists (a real worker?); use --swap-task to put it back afterwards")
        return
    backup = None
    was_running = False
    if existing:
        backup = ps_capture("powershell.exe", f"Export-ScheduledTask -TaskName '{TASK_NAME}'")
        was_running = ps_capture("powershell.exe", f"(Get-ScheduledTask -TaskName '{TASK_NAME}').State") == "Running"
        remove_task("powershell.exe")
    local = tmp / f"{label}-localappdata"
    local.mkdir(parents=True, exist_ok=True)
    log = tmp / f"{label}-stub.log"
    root = local / "Pleiades" / "worker"
    app_exe = root / "app" / "python" / "pleiades-worker.exe"
    token = root / "gateway" / "worker.token"
    base_env = dict(os.environ, LOCALAPPDATA=str(local), PLEIADES_STUB_LOG=str(log))
    base_env.pop("PLEIADES_CODE", None)
    # The installer is the rendered one the server would send (rendered here from the same renderer).
    from server.workers.install import render_installer  # noqa: PLC0415

    script = tmp / f"{label}-install.ps1"
    script.write_text(render_installer((ROOT / "worker" / "install" / "templates" / "install.ps1").read_text("utf-8"),
                                       f"https://127.0.0.1:{server.port}", pki.fingerprint, pki.pin), "utf-8")

    def invoke(extra: str, code: str | None) -> boot.Run:
        env = dict(base_env)
        if code:
            env["PLEIADES_CODE"] = code
        return boot.run_windows(exe, f"& '{script}' {extra}", env, "yes")

    def stub_calls(word: str) -> int:
        return sum(1 for line in (log.read_text("utf-8").splitlines() if log.exists() else []) if f"cli {word}" in line)

    try:
        if boot.windows_store_has(exe, pki.sha1):
            boot.windows_store_remove(pki.sha1)
        # The CA must be trusted for the installer's normal verified HTTPS downloads (as after the Bootstrap_Command).
        add = ("$s=[Security.Cryptography.X509Certificates.X509Store]::new('Root','CurrentUser');$s.Open('ReadWrite');"
               f"$s.Add([Security.Cryptography.X509Certificates.X509Certificate2]::new('{pki.folder / 'platform-ca.crt'}'));$s.Close()")
        boot.run_windows(exe, add, dict(os.environ), "yes")
        if not boot.windows_store_has(exe, pki.sha1):
            for case in names:
                rep.record(f"{label}/{case}", "SKIP", "the test CA could not be added to CurrentUser\\Root")
            return

        server.corrupt = True
        run = invoke("", sec.good_code)
        server.corrupt = False
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/corrupted", [
            ("non-zero exit code", run.code != 0),
            ("checksum mismatch reported", "SHA-256 mismatch" in out),
            ("no app dir", not (root / "app").exists()),
            ("no registration", not token.exists()),
            ("no scheduled task", task_state(exe) == "absent"),
        ], out, sec)

        run = invoke("", sec.wrong_code)
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/wrong-code", [
            ("non-zero exit code", run.code != 0),
            ("registration failure shown", "Registration failed" in out),
            ("no registration", not token.exists()),
            ("no scheduled task", task_state(exe) == "absent"),
        ], out, sec)

        run = invoke("", sec.good_code)
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/fresh", [
            ("exit code 0", run.code == 0),
            ("checksum verified", "Checksum verified" in out),
            ("bundle extracted in %LOCALAPPDATA%\\Pleiades\\worker\\app", app_exe.is_file()),
            ("registered (token in the state folder)", token.is_file() and token.read_text() == sec.token),
            ("scheduled task created", task_state(exe) == "present"),
            ("worker name and next step shown", "installed in" in out and "Next step" in out),
            ("downloaded from the test Gateway only", all(u.startswith(("/install", "/platform", "/trust", "/worker-bundles"))
                                                          for u in server.requests)),
        ], out, sec)

        before = token.read_text() if token.exists() else ""
        registers = stub_calls("register")
        run = invoke("", None)
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/update", [
            ("exit code 0", run.code == 0),
            ("no code asked, no new registration", stub_calls("register") == registers and "Registration code" not in out),
            ("token unchanged", token.exists() and token.read_text() == before == sec.token),
            ("bundle still installed", app_exe.is_file()),
            ("scheduled task present", task_state(exe) == "present"),
        ], out, sec)

        run = invoke("-Uninstall", None)
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/uninstall", [
            ("exit code 0", run.code == 0),
            ("scheduled task removed", task_state(exe) == "absent"),
            ("app dir removed", not (root / "app").exists()),
            ("registration kept", token.exists()),
        ], out, sec)
    except Exception as exc:  # noqa: BLE001
        rep.record(f"{label}/error", "FAIL", f"{type(exc).__name__}: {exc}")
    finally:
        server.corrupt = False
        remove_task("powershell.exe")
        if boot.windows_store_has("powershell.exe", pki.sha1):
            boot.windows_store_remove(pki.sha1)
        if backup:
            xml = tmp / "task-backup.xml"
            xml.write_text(backup, "utf-16")
            ps_capture("powershell.exe", f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Xml (Get-Content -Raw '{xml}')"
                       + (f";Start-ScheduledTask -TaskName '{TASK_NAME}'" if was_running else ""))


# ---------------------------------------------------------------------------------------------------
# Linux
# ---------------------------------------------------------------------------------------------------

_LINUX_SETUP = r"""
mkdir -p /etc/systemd/system
printf '#!/bin/sh\necho "$*" >> /tmp/systemctl.log\nexit 0\n' > /usr/local/bin/systemctl
chmod +x /usr/local/bin/systemctl
"""


def linux_cases(rep: Report, sec: Secrets, pki, server, container: str) -> None:
    from server.workers.install import render_bootstrap  # noqa: PLC0415

    command = render_bootstrap(DOCKER_HOST_NAME, server.port, pki.fingerprint, pki.pin)["linux"]
    assert command.endswith(" | bash"), command

    def run(script: str, code: str | None = None) -> tuple[int, str]:
        args = ["docker", "exec"] + (["-e", f"PLEIADES_CODE={code}"] if code else []) + [container, "bash", "-c", script]
        done = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=CASE_TIMEOUT)
        return done.returncode, done.stdout + done.stderr

    def one_line(extra: str) -> str:
        return command[: -len("bash")] + f"bash -s -- {extra}"

    def test(expr: str) -> bool:
        return run(f"{expr}")[0] == 0

    def count(pattern: str, path: str) -> int:
        out = run(f"grep -c -- '{pattern}' {path} 2>/dev/null || true")[1].strip()
        return int(out) if out.isdigit() else 0

    token_path = "/var/lib/pleiades-worker/worker.token"
    unit = "/etc/systemd/system/pleiades-worker.service"
    py = "/opt/pleiades-worker/python/bin/python3"

    code, out = run(_LINUX_SETUP)
    if code != 0:
        rep.record("linux-debian/setup", "FAIL", out.strip()[-200:])
        return

    server.corrupt = True
    code, out = run(one_line("--yes"), sec.good_code)
    server.corrupt = False
    rep.check("linux-debian/corrupted", [
        ("non-zero exit code", code != 0),
        ("checksum mismatch reported", "does not match the manifest" in out and "Nothing was installed" in out),
        ("no bundle installed", not test(f"test -e {py}")),
        ("no registration", not test(f"test -e {token_path}")),
        ("no service unit", not test(f"test -e {unit}")),
    ], out, sec)

    code, out = run(one_line("--yes"), sec.wrong_code)
    rep.check("linux-debian/wrong-code", [
        ("non-zero exit code", code != 0),
        ("refused code reported", "refused the registration code" in out),
        ("no registration", not test(f"test -e {token_path}")),
        ("no service unit", not test(f"test -e {unit}")),
        ("service never enabled", count("enable", "/tmp/systemctl.log") == 0),
    ], out, sec)

    code, out = run(one_line("--yes"), sec.good_code)
    rep.check("linux-debian/fresh", [
        ("exit code 0", code == 0),
        ("fingerprint and checksum verified", "fingerprint verified" in out and "checksum verified" in out),
        ("bundle installed", test(f"test -x {py}")),
        ("registered with the machine name",
         test(f"grep -q -- \"--name $(hostname)\" /tmp/pleiades-stub.log")),
        ("token stored", test(f"test \"$(cat {token_path})\" = '{sec.token}'")),
        ("systemd unit written for a dedicated user", test(f"grep -q '^User=pleiades-worker' {unit}")
         and test("id pleiades-worker")),
        ("service enabled and started", count("enable pleiades-worker", "/tmp/systemctl.log") == 1
         and count("restart pleiades-worker", "/tmp/systemctl.log") == 1),
        ("worker name and next step shown", "is installed and the service" in out and "Next step" in out),
        ("Ollama hint shown, nothing downloaded for it", "Install Ollama from https://ollama.com/download" in out),
    ], out, sec)

    registers = count("cli register", "/tmp/pleiades-stub.log")
    code, out = run(one_line("--yes"))
    rep.check("linux-debian/update", [
        ("exit code 0", code == 0),
        ("kept the registration without a code", "Already registered" in out
         and count("cli register", "/tmp/pleiades-stub.log") == registers),
        ("token unchanged", test(f"test \"$(cat {token_path})\" = '{sec.token}'")),
        ("service restarted", count("restart pleiades-worker", "/tmp/systemctl.log") == 2),
    ], out, sec)

    code, out = run(one_line("--uninstall"))
    rep.check("linux-debian/uninstall", [
        ("exit code 0", code == 0),
        ("service disabled", count("disable --now pleiades-worker", "/tmp/systemctl.log") >= 1),
        ("unit removed", not test(f"test -e {unit}")),
        ("bundle removed", not test(f"test -e {py}")),
        ("registration kept", test(f"test \"$(cat {token_path})\" = '{sec.token}'")),
    ], out, sec)


def docker_ok() -> str | None:
    if shutil.which("docker") is None:
        return "docker not found"
    done = subprocess.run(["docker", "info"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    return None if done.returncode == 0 else "the docker daemon is not reachable"


# ---------------------------------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default="linux",
                        help="comma list of linux, windows-ps5, windows-pwsh (default: linux; the Windows cases are opt-in)")
    parser.add_argument("--swap-task", action="store_true",
                        help="when a scheduled task 'pleiades-worker' exists, export it, run the Windows cases and put it back")
    args = parser.parse_args(argv)
    selected = {item.strip() for item in args.only.split(",") if item.strip()}
    on_windows = os.name == "nt"

    tmp = Path(tempfile.mkdtemp(prefix="pleiades-e2e-installer-"))
    rep = Report()
    sec = Secrets()
    servers: list[InstallerServer] = []
    container = ""
    win_server = None
    image_built = False
    pki = None
    try:
        pki = boot.generate_pki(tmp)
        bundles: dict[str, bytes] = {}
        linux_name, linux_data = build_linux_bundle(sec, "0.0.0-e2e")
        bundles[linux_name] = linux_data
        windows_wanted = on_windows and selected & {"windows-ps5", "windows-pwsh"}
        windows_reason = None if on_windows else "Windows only"
        if windows_wanted:
            built = build_windows_bundle(sec, "0.0.0-e2e", tmp)
            if isinstance(built, str):
                windows_reason = built
            else:
                bundles[built[0]] = built[1]

        for key, label, exe in (("windows-ps5", "powershell.exe", shutil.which("powershell.exe")),
                                ("windows-pwsh", "pwsh", shutil.which("pwsh"))):
            if key not in selected:
                continue
            reason = windows_reason or (None if exe else f"{label} not found")
            if reason:
                for case in ("corrupted", "wrong-code", "fresh", "update", "uninstall"):
                    rep.record(f"{label}/{case}", "SKIP", reason)
                continue
            if win_server is None:
                win_server = InstallerServer(pki, "127.0.0.1", bundles)
                servers.append(win_server)
            windows_cases(rep, sec, pki, win_server, tmp, label, exe, args.swap_task)

        if "linux" in selected:
            reason = docker_ok()
            if reason:
                for case in ("corrupted", "wrong-code", "fresh", "update", "uninstall"):
                    rep.record(f"linux-debian/{case}", "SKIP", reason)
            else:
                had_image = subprocess.run(["docker", "image", "inspect", boot.DOCKER_IMAGE], capture_output=True,
                                           stdin=subprocess.DEVNULL).returncode == 0
                reason = boot.prepare_docker_image()
                image_built = not had_image and reason is None
                if reason:
                    for case in ("corrupted", "wrong-code", "fresh", "update", "uninstall"):
                        rep.record(f"linux-debian/{case}", "SKIP", reason)
                else:
                    # The container reaches the host through host.docker.internal: this listener is not
                    # loopback-only. It serves the public certificates and the stub bundle only.
                    docker_server = InstallerServer(pki, "0.0.0.0", bundles)  # noqa: S104
                    servers.append(docker_server)
                    container = "pleiades-e2e-installer-" + secrets.token_hex(4)
                    started = subprocess.run(
                        ["docker", "run", "-d", "--name", container, "--add-host", f"{DOCKER_HOST_NAME}:host-gateway",
                         boot.DOCKER_IMAGE, "sleep", "3000"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
                    if started.returncode != 0:
                        container = ""
                        rep.record("linux-debian/setup", "FAIL", started.stderr.strip()[-200:])
                    else:
                        linux_cases(rep, sec, pki, docker_server, container)
    finally:
        for server in servers:
            server.stop()
        if container:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True, stdin=subprocess.DEVNULL)
        if image_built:
            subprocess.run(["docker", "rmi", boot.DOCKER_IMAGE], capture_output=True, stdin=subprocess.DEVNULL)
        leftover = []
        if on_windows and pki is not None and shutil.which("powershell.exe"):
            if boot.windows_store_has("powershell.exe", pki.sha1):
                boot.windows_store_remove(pki.sha1)
            if boot.windows_store_has("powershell.exe", pki.sha1):
                leftover.append(f"the test CA is still in CurrentUser\\Root (thumbprint {pki.sha1})")
        shutil.rmtree(tmp, ignore_errors=True)
        for item in leftover:
            print(f"[FAIL] cleanup - {item}", flush=True)

    print("\nSummary")
    for name, status, _ in rep.results:
        print(f"  {status:<5} {name}")
    counts = {s: sum(r[1] == s for r in rep.results) for s in ("PASS", "FAIL", "SKIP")}
    print(f"  passed={counts['PASS']} failed={counts['FAIL']} skipped={counts['SKIP']}")
    return 1 if counts["FAIL"] or leftover else 0


if __name__ == "__main__":
    sys.exit(main())

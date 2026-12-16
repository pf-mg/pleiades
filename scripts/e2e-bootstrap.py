#!/usr/bin/env python3
"""End-to-end test of the worker Bootstrap_Commands.

A Platform_CA and a server certificate are generated at run time
with ``scripts/platform-ca.py`` in a temporary store (deleted at the end, never committed). A local TLS
server serves ``/platform-ca.crt``, ``/trust-bundle.pem``, ``/install.ps1`` and ``/install.sh``.

Interpreters (each one is skipped cleanly when it is missing):

* ``powershell.exe`` (Windows PowerShell 5.1) and ``pwsh`` (PowerShell 7): the Windows Bootstrap_Command
  rendered by ``server.workers.install.render_bootstrap`` runs against the server on 127.0.0.1.
* ``docker``: ``worker/install/install.sh`` runs in a Debian container against the same certificates.
  install.sh gets ``--ca-fingerprint`` and ``--server-pin`` as options because no renderer injects them yet,
  and runs with ``bash`` (its shebang). The rendered Linux command is checked up to its ``| bash``: the pinned
  ``curl`` must download install.sh with the right pin and fail with a wrong one.

Cases per interpreter:

* match: the fingerprint is right, the CA enters the trust store and the installer is downloaded.
* mismatch: nothing is installed and nothing is downloaded after the handshake.
* declined: the fingerprint is right but the store refuses the CA (the Windows confirmation is answered
  "No"; on Linux the question is not confirmed), so the system trust store stays unchanged.

The Windows cases use ``CurrentUser\\Root`` only. Windows shows a confirmation when a root is added or
removed; the test answers it by posting IDYES or IDNO to that dialog of the test process only. The imported test certificate
is removed after every case and again in a final ``finally``; the run fails if it is still there.

Run: ``.venv\\Scripts\\python.exe scripts/e2e-bootstrap.py [--only windows-ps5,windows-pwsh,linux]``.
Exit code 0 when every case that ran passed (skips are not failures), 1 otherwise.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import importlib.util
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SERVER_NAME = "e2e-bootstrap"
DOCKER_IMAGE = "pleiades-e2e-bootstrap:debian"
DOCKER_DOCKERFILE = """FROM debian:bookworm-slim
RUN apt-get update \\
 && apt-get install -y --no-install-recommends curl openssl ca-certificates util-linux \\
 && rm -rf /var/lib/apt/lists/*
"""
DOCKER_HOST_NAME = "host.docker.internal"
CASE_TIMEOUT = 150


# ---------------------------------------------------------------------------------------------------
# Certificates
# ---------------------------------------------------------------------------------------------------


def _load_ca_tool():
    spec = importlib.util.spec_from_file_location("platform_ca_tool", ROOT / "scripts" / "platform-ca.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass
class Pki:
    store: Path
    folder: Path
    fingerprint: str  # CA SHA-256, lowercase hex
    sha1: str  # CA SHA-1, uppercase hex (the Windows thumbprint)
    pin: str  # base64 SHA-256 of the server public key
    ca_pem: bytes


def generate_pki(base: Path) -> Pki:
    """Create the CA and the server certificate in ``base`` through the CA_Tool commands."""
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415

    tool = _load_ca_tool()
    passphrase = secrets.token_urlsafe(24)  # never printed, never stored outside this process
    tool.getpass.getpass = lambda prompt="": passphrase
    store = base / "ca"
    for argv in (
        ["init", "--store", str(store), "--name", "Pleiades E2E Bootstrap Test CA"],
        ["issue", "--store", str(store), "--server", SERVER_NAME, "--ip", "127.0.0.1", "--dns", "localhost",
         "--dns", DOCKER_HOST_NAME],
    ):
        code = tool.main(argv)
        if code != 0:
            raise SystemExit(f"platform-ca.py {argv[0]} failed with {code}")
    folder = store / "servers" / SERVER_NAME
    ca_pem = (folder / "platform-ca.crt").read_bytes()
    ca = x509.load_pem_x509_certificate(ca_pem)
    der = ca.public_bytes(serialization.Encoding.DER)
    leaf = x509.load_pem_x509_certificate((folder / "server.crt").read_bytes())
    return Pki(
        store=store,
        folder=folder,
        fingerprint=hashlib.sha256(der).hexdigest(),
        sha1=hashlib.sha1(der).hexdigest().upper(),  # noqa: S324 - Windows thumbprint, not a security use
        pin=tool.spki_pin(leaf),
        ca_pem=ca_pem,
    )


# ---------------------------------------------------------------------------------------------------
# TLS server
# ---------------------------------------------------------------------------------------------------


class TlsServer:
    """HTTPS server with the worker-port files. ``requests`` records every request path."""

    def __init__(self, pki: Pki, bind: str, install_ps1: str, install_sh: bytes) -> None:
        self.requests: list[str] = []
        self._lock = threading.Lock()
        files = {
            "/platform-ca.crt": pki.folder / "platform-ca.crt",
            "/trust-bundle.pem": pki.folder / "trust-bundle.pem",
        }
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                with server._lock:
                    server.requests.append(self.path)
                if self.path in files:
                    body = files[self.path].read_bytes()
                elif self.path == "/install.ps1":
                    body = install_ps1.replace("{{WORKER_URL}}", server.url_for(self.headers.get("Host", ""))).encode()
                elif self.path == "/install.sh":
                    body = install_sh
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
        # A refused handshake (the mismatch cases) is expected: no traceback on the console.
        self._httpd.handle_error = lambda _request, _address: None
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @staticmethod
    def url_for(host_header: str) -> str:
        return f"https://{host_header}"

    def start(self) -> "TlsServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def reset(self) -> None:
        with self._lock:
            self.requests.clear()

    def snapshot(self) -> list[str]:
        with self._lock:
            return list(self.requests)


# ---------------------------------------------------------------------------------------------------
# Windows helpers
# ---------------------------------------------------------------------------------------------------

# Windows asks for a confirmation (a "Security Warning" message box, class #32770, in the process that
# adds or removes the root). The answer is posted to that dialog only: WM_COMMAND with IDYES or IDNO.
_WM_COMMAND, _IDYES, _IDNO = 0x0111, 6, 7


class DialogAnswerer(threading.Thread):
    """Answers the root store confirmations of one process until ``stop`` is called."""

    def __init__(self, pid: int, answer: str) -> None:
        super().__init__(daemon=True)
        self.pid, self.button = pid, _IDYES if answer == "yes" else _IDNO
        self.answered = 0
        self._stop_event = threading.Event()

    def run(self) -> None:
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.GetDlgItem.restype = wintypes.HWND
        user32.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        found: list[int] = []

        def callback(hwnd, _lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == self.pid and user32.IsWindowVisible(hwnd):
                name = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(hwnd, name, 64)
                if name.value == "#32770" and user32.GetDlgItem(hwnd, self.button):
                    found.append(hwnd)
            return True

        handled: set[int] = set()
        while not self._stop_event.is_set():
            found.clear()
            user32.EnumWindows(enum_proc(callback), 0)
            for hwnd in found:
                if hwnd not in handled:
                    user32.PostMessageW(hwnd, _WM_COMMAND, self.button, user32.GetDlgItem(hwnd, self.button) or 0)
                    handled.add(hwnd)
                    self.answered += 1
            self._stop_event.wait(0.2)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(5)

def _encode(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


@dataclass
class Run:
    code: int
    output: str
    dialog_answered: bool = False


def run_windows(exe: str, script: str, env: dict[str, str], answer: str) -> Run:
    """Run ``script`` in ``exe`` and answer the root store confirmation with ``answer`` (yes/no)."""
    proc = subprocess.Popen(
        [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-OutputFormat", "Text", "-EncodedCommand",
         _encode("$ProgressPreference='SilentlyContinue';" + script)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
        text=True, encoding="utf-8", errors="replace",
    )
    answerer = DialogAnswerer(proc.pid, answer)
    answerer.start()
    try:
        output, _ = proc.communicate(timeout=CASE_TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate()
        output += "\n[timeout]"
    finally:
        answerer.stop()
    return Run(proc.returncode if proc.returncode is not None else -1, output, answerer.answered > 0)


def windows_store_has(exe: str, thumbprint: str) -> bool:
    # The .NET store API, not the Cert: drive: the drive is missing when the PowerShell modules of
    # another edition are on PSModulePath.
    script = (
        "$s=[Security.Cryptography.X509Certificates.X509Store]::new('Root','CurrentUser');$s.Open('ReadOnly');"
        f"$n=@($s.Certificates | Where-Object {{ $_.Thumbprint -eq '{thumbprint}' }}).Count;$s.Close();"
        "if ($n -gt 0) { 'present' } else { 'absent' }"
    )
    out = subprocess.run(
        [exe, "-NoProfile", "-Command", script], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60
    ).stdout
    if "present" not in out and "absent" not in out:
        raise RuntimeError(f"cannot read the CurrentUser\\Root store with {exe}")
    return "present" in out

def windows_store_remove(thumbprint: str) -> None:
    """Remove the test certificate from CurrentUser\\Root (answers the Windows confirmation)."""
    script = (
        "$s=[Security.Cryptography.X509Certificates.X509Store]::new('Root','CurrentUser');$s.Open('ReadWrite');"
        f"foreach($c in @($s.Certificates | Where-Object {{ $_.Thumbprint -eq '{thumbprint}' }})){{$s.Remove($c)}};$s.Close()"
    )
    run_windows("powershell.exe", script, dict(os.environ), "yes")


# ---------------------------------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------------------------------


@dataclass
class Result:
    name: str
    status: str  # PASS, FAIL, SKIP
    detail: str = ""


@dataclass
class Context:
    pki: Pki
    tmp: Path
    server: TlsServer
    docker_server: TlsServer | None = None
    results: list[Result] = field(default_factory=list)

    def record(self, name: str, status: str, detail: str = "") -> None:
        self.results.append(Result(name, status, detail))
        suffix = f" - {detail}" if detail else ""
        print(f"[{status}] {name}{suffix}", flush=True)


def _checks(ctx: Context, name: str, checks: list[tuple[str, bool]], output: str) -> None:
    failed = [label for label, ok in checks if not ok]
    if failed:
        tail = output.strip().splitlines()[-8:]
        ctx.record(name, "FAIL", "; ".join(failed) + ("\n    " + "\n    ".join(tail) if tail else ""))
    else:
        ctx.record(name, "PASS")


def decode_clixml(output: str) -> str:
    """Windows PowerShell 5.1 writes stderr as CLIXML when it is redirected: keep the error text only."""
    if "#< CLIXML" not in output:
        return output
    import html  # noqa: PLC0415
    import re  # noqa: PLC0415

    plain = [line for line in output.splitlines() if not line.startswith(("#< CLIXML", "<Objs"))]
    errors = "".join(html.unescape(part) for part in re.findall(r'<S S="Error">(.*?)</S>', output, re.S))
    return "\n".join(plain) + "\n" + errors.replace("_x000D__x000A_", "\n")


def shows_fingerprints(output: str, expected: str, received: str) -> bool:
    """Both fingerprints in the output, ignoring case, line wrapping and separators."""
    output = decode_clixml(output)
    flat = "".join(ch for ch in output.lower() if ch.isalnum())
    return expected.lower() in flat and received.lower() in flat


def render_windows(ctx: Context, fingerprint: str) -> str:
    from server.workers.install import render_bootstrap  # noqa: PLC0415

    return render_bootstrap("127.0.0.1", ctx.server.port, fingerprint, ctx.pki.pin)["windows"]


def windows_cases(ctx: Context, label: str, exe: str) -> None:
    pki = ctx.pki
    wrong = hashlib.sha256(secrets.token_bytes(16)).hexdigest()
    for case in ("match", "mismatch", "declined"):
        name = f"{label}/{case}"
        local = ctx.tmp / f"{label}-{case}-localappdata"
        local.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, LOCALAPPDATA=str(local))
        bundle = local / "Pleiades" / "worker" / "gateway" / "trust-bundle.pem"
        ctx.server.reset()
        try:
            if windows_store_has(exe, pki.sha1):
                windows_store_remove(pki.sha1)
            command = render_windows(ctx, wrong if case == "mismatch" else pki.fingerprint)
            run = run_windows(exe, command, env, "no" if case == "declined" else "yes")
            requests = ctx.server.snapshot()
            in_store = windows_store_has(exe, pki.sha1)
            if case == "match":
                checks = [
                    # The fake server holds no Worker_Bundle: the installer stops at the manifest (non-zero exit)
                    # after the trust step; the full install is checked by scripts/e2e-installer.py.
                    ("CA imported in CurrentUser\\Root", in_store),
                    ("install.ps1 downloaded over verified HTTPS", "/install.ps1" in requests),
                    ("trust-bundle.pem saved in the state folder", bundle.is_file()
                     and bundle.read_bytes() == (pki.folder / "trust-bundle.pem").read_bytes()),
                    ("installer went on to request the worker bundle manifest",
                     "/worker-bundles/manifest.json" in requests),
                ]
            elif case == "mismatch":
                checks = [
                    ("non-zero exit code", run.code != 0),
                    ("expected and received fingerprints shown", shows_fingerprints(run.output, wrong, pki.fingerprint)),
                    ("CA not imported", not in_store),
                    ("nothing downloaded", requests == []),
                    ("nothing saved", not bundle.exists()),
                ]
            else:
                checks = [
                    ("non-zero exit code", run.code != 0),
                    ("confirmation was shown and declined", run.dialog_answered),
                    ("CA not imported", not in_store),
                    ("installer not downloaded", "/install.ps1" not in requests),
                    ("nothing saved", not bundle.exists()),
                ]
            _checks(ctx, name, checks, decode_clixml(run.output))
        except Exception as exc:  # noqa: BLE001
            ctx.record(name, "FAIL", f"{type(exc).__name__}: {exc}")
        finally:
            if windows_store_has(exe, pki.sha1):
                windows_store_remove(pki.sha1)


# ---------------------------------------------------------------------------------------------------
# Linux (Debian container)
# ---------------------------------------------------------------------------------------------------

# Runs inside the container. systemctl and uv are stubs: the test covers the certificate step and the
# state folder. install.sh stops at the registration step because no registration code is given.
_CONTAINER_SCRIPT = r"""
set -u
printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/systemctl
printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/uv
chmod +x /usr/local/bin/systemctl /usr/local/bin/uv
# The rendered Linux command, with "| bash" replaced by a file, must download install.sh
# with the server public key pinned (a wrong pin must fail the handshake).
if eval "$RENDERED_FETCH" > /tmp/downloaded-install.sh 2>/tmp/fetch.err && cmp -s /tmp/downloaded-install.sh /worker/install/install.sh; then
    echo "E2E_PINNED_FETCH=ok"
else
    echo "E2E_PINNED_FETCH=failed"; cat /tmp/fetch.err
fi
bash /worker/install/install.sh --server "$SERVER" --ca-fingerprint "$FINGERPRINT" --server-pin "$PIN" \
    --prefix /opt/pleiades-worker $EXTRA
code=$?
echo "E2E_EXIT=$code"
for f in /usr/local/share/ca-certificates/rocket-platform-ca.crt /var/lib/pleiades-worker/trust-bundle.pem; do
    if [ -s "$f" ]; then echo "E2E_FILE_PRESENT=$f"; else echo "E2E_FILE_ABSENT=$f"; fi
done
exit 0
"""


def _docker(args: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, **kwargs)


def prepare_docker_image() -> str | None:
    """Build the Debian test image. Returns a reason when it cannot be built."""
    if _docker(["info"], timeout=60).returncode != 0:
        return "the docker daemon is not reachable"
    if _docker(["image", "inspect", DOCKER_IMAGE], timeout=60).returncode == 0:
        return None
    build = subprocess.run(
        ["docker", "build", "-t", DOCKER_IMAGE, "-"], input=DOCKER_DOCKERFILE, capture_output=True, text=True, timeout=900
    )
    if build.returncode != 0:
        return "cannot build the Debian image: " + (build.stderr.strip().splitlines() or ["?"])[-1]
    return None


def rendered_fetch(port: int, pin: str) -> str:
    """The rendered Linux Bootstrap_Command without its final ``| bash``."""
    from server.workers.install import render_bootstrap  # noqa: PLC0415

    command = render_bootstrap(DOCKER_HOST_NAME, port, "0" * 64, pin)["linux"]
    assert command.endswith(" | bash"), command
    return command[: -len(" | bash")]


def linux_cases(ctx: Context) -> None:
    pki = ctx.pki
    server = ctx.docker_server
    assert server is not None
    wrong = hashlib.sha256(secrets.token_bytes(16)).hexdigest()
    wrong_pin = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    worker_dir = ROOT / "worker"
    for case in ("match", "mismatch", "declined"):
        name = f"linux-debian/{case}"
        server.reset()
        try:
            # --yes installs in the system store; without it and without a terminal the question is declined.
            extra = "--yes" if case == "match" else ""
            proc = _docker(
                [
                    "run", "--rm", "--add-host", f"{DOCKER_HOST_NAME}:host-gateway",
                    "-v", f"{worker_dir}:/worker:ro",
                    "-e", f"SERVER=https://{DOCKER_HOST_NAME}:{server.port}",
                    "-e", f"FINGERPRINT={wrong if case == 'mismatch' else pki.fingerprint}",
                    "-e", f"PIN={pki.pin}", "-e", f"EXTRA={extra}",
                    "-e", f"RENDERED_FETCH={rendered_fetch(server.port, wrong_pin if case == 'mismatch' else pki.pin)}",
                    DOCKER_IMAGE, "bash", "-c", _CONTAINER_SCRIPT,
                ],
                timeout=CASE_TIMEOUT,
            )
            output = proc.stdout + proc.stderr
            requests = server.snapshot()
            present = {line.split("=", 1)[1] for line in output.splitlines() if line.startswith("E2E_FILE_PRESENT=")}
            store_file = "/usr/local/share/ca-certificates/rocket-platform-ca.crt"
            bundle_file = "/var/lib/pleiades-worker/trust-bundle.pem"
            verified = "fingerprint verified" in output
            if case == "match":
                checks = [
                    ("container ran", "E2E_EXIT=" in output),
                    ("rendered curl with the pinned key downloaded install.sh", "E2E_PINNED_FETCH=ok" in output),
                    ("fingerprint verified", verified),
                    ("CA installed in the system store", store_file in present
                     and "installed in the system trust store" in output),
                    # See the Windows case: the saved trust-bundle.pem is checked by scripts/e2e-installer.py.
                    ("installer went on to request the worker bundle manifest",
                     "/worker-bundles/manifest.json" in requests),
                ]
            elif case == "mismatch":
                checks = [
                    ("rendered curl with a wrong pin refused", "E2E_PINNED_FETCH=failed" in output),
                    ("non-zero exit code", "E2E_EXIT=1" in output),
                    ("expected and received fingerprints shown", pki.fingerprint in output and wrong in output),
                    ("system store unchanged", store_file not in present),
                    ("nothing saved", bundle_file not in present),
                    ("only platform-ca.crt downloaded", requests == ["/platform-ca.crt"]),
                ]
            else:
                checks = [
                    ("container ran", "E2E_EXIT=" in output),
                    ("fingerprint verified", verified),
                    ("system store unchanged", store_file not in present
                     and "System trust store left unchanged" in output),
                ]
            _checks(ctx, name, checks, output)
        except Exception as exc:  # noqa: BLE001
            ctx.record(name, "FAIL", f"{type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default="windows-ps5,windows-pwsh,linux",
                        help="comma separated: windows-ps5, windows-pwsh, linux")
    selected = {item.strip() for item in parser.parse_args(argv).only.split(",") if item.strip()}

    interpreters: list[tuple[str, str, str | None]] = []  # (key, label, executable or None)
    on_windows = os.name == "nt"
    interpreters.append(("windows-ps5", "powershell.exe", shutil.which("powershell.exe") if on_windows else None))
    interpreters.append(("windows-pwsh", "pwsh", shutil.which("pwsh") if on_windows else None))

    tmp = Path(tempfile.mkdtemp(prefix="pleiades-e2e-bootstrap-"))
    ctx: Context | None = None
    servers: list[TlsServer] = []
    pki: Pki | None = None
    try:
        pki = generate_pki(tmp)
        install_ps1 = (ROOT / "worker" / "install" / "templates" / "install.ps1").read_text(encoding="utf-8")
        install_sh = (ROOT / "worker" / "install" / "install.sh").read_bytes()
        loopback = TlsServer(pki, "127.0.0.1", install_ps1, install_sh).start()
        servers.append(loopback)
        ctx = Context(pki=pki, tmp=tmp, server=loopback)

        for key, label, exe in interpreters:
            if key not in selected:
                continue
            if exe is None:
                reason = "Windows only" if not on_windows else f"{label} not found"
                for case in ("match", "mismatch", "declined"):
                    ctx.record(f"{label}/{case}", "SKIP", reason)
                continue
            windows_cases(ctx, label, exe)

        if "linux" in selected:
            reason = "docker not found" if shutil.which("docker") is None else prepare_docker_image()
            if reason:
                for case in ("match", "mismatch", "declined"):
                    ctx.record(f"linux-debian/{case}", "SKIP", reason)
            else:
                # The container reaches the host through host.docker.internal, so this listener is not
                # loopback-only. It serves public certificates only; the CA key is never in the folder.
                ctx.docker_server = TlsServer(pki, "0.0.0.0", install_ps1, install_sh).start()  # noqa: S104
                servers.append(ctx.docker_server)
                linux_cases(ctx)
    finally:
        for server in servers:
            server.stop()
        leftover = False
        if pki is not None and on_windows:
            exe = shutil.which("powershell.exe")
            if exe and windows_store_has(exe, pki.sha1):
                windows_store_remove(pki.sha1)
            leftover = bool(exe and windows_store_has(exe, pki.sha1))
        shutil.rmtree(tmp, ignore_errors=True)
        if leftover:
            print("[FAIL] cleanup - the test CA is still in CurrentUser\\Root; remove thumbprint "
                  f"{pki.sha1} by hand", flush=True)

    results = ctx.results if ctx else []
    print("\nSummary")
    for result in results:
        print(f"  {result.status:<5} {result.name}")
    counts = {s: sum(r.status == s for r in results) for s in ("PASS", "FAIL", "SKIP")}
    print(f"  passed={counts['PASS']} failed={counts['FAIL']} skipped={counts['SKIP']}")
    return 1 if counts["FAIL"] or leftover else 0


if __name__ == "__main__":
    sys.exit(main())

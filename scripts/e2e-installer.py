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
* vllm-message (Linux): no runtime answers, the install finishes and shows how to install vLLM, with no ollama.com and no advice to install Ollama (4.1-4.3).
* update: a second run keeps the registration and asks no code (9.11). It is also the upgrade path of an installed worker.
  On Windows the install runs ``default-runtime ollama`` (the stub only records it; the CLI keeps an explicit value).
* uninstall: service and files removed, registration kept (9.15).
* ollama-* (Windows only, after uninstall): fresh install (returns while the setup's child runs, the app
  inherits OLLAMA_MAX_LOADED_MODELS=1, temp folder gone), wrong hash, unsigned stub, setup exit code 1, 404 from
  the store, ``-NoOllama`` and Ollama already answering. The real Ollama is never touched: LOCALAPPDATA and TEMP
  are test folders, the probes use unused ports, the user's persistent OLLAMA_MAX_LOADED_MODELS is saved and put
  back, and only processes whose image is under the test LOCALAPPDATA are stopped. When a real Ollama answers on
  127.0.0.1:11434 the fake app listens on another port (the installer's final poll is fixed to 11434).
* tuning-* (Windows only, after the ollama-* cases): the Ollama tuning of the installer with a stub ``nvidia-smi``, a stub
  Ollama folder with and without ``lib\\ollama\\cuda_v12`` and a fake Ollama (``/api/tags``, ``/api/show``, ``/api/ps``,
  ``/api/generate``). They write the persistent user values of the four Tuning_Variables (saved first, put back at the end)
  and need 127.0.0.1:11434 free: they are skipped when something answers there, when a Tuning_Variable is set for the
  whole machine, and the Defender case when the session is elevated.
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
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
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
using System.Diagnostics;
using System.IO;
using System.Text;
class Stub {
  static int Main(string[] a) {
    string log = Environment.GetEnvironmentVariable("PLEIADES_STUB_LOG");
    if (!string.IsNullOrEmpty(log)) File.AppendAllText(log, string.Join(" ", a) + "\\n");
    if (a.Length < 3 || a[0] != "-m" || a[1] != "cli") return 2;
    string home = Environment.GetEnvironmentVariable("PLEIADES_WORKER_HOME");
    // The hidden tuning-* commands are pure Python in the real worker: with PLEIADES_E2E_PYTHON and
    // PLEIADES_E2E_WORKER_SRC set, the stub runs the real CLI for them. Without them it prints nothing.
    if (a[2].StartsWith("tuning-")) {
      string py = Environment.GetEnvironmentVariable("PLEIADES_E2E_PYTHON");
      string src = Environment.GetEnvironmentVariable("PLEIADES_E2E_WORKER_SRC");
      if (string.IsNullOrEmpty(py) || string.IsNullOrEmpty(src)) return 0;
      StringBuilder args = new StringBuilder("-m cli");
      for (int i = 2; i < a.Length; i++) args.Append(' ').Append('"').Append(a[i]).Append('"');
      ProcessStartInfo info = new ProcessStartInfo(py, args.ToString());
      info.UseShellExecute = false;
      info.RedirectStandardOutput = true;
      info.EnvironmentVariables["PYTHONPATH"] = src;
      using (Process p = Process.Start(info)) {
        string text = p.StandardOutput.ReadToEnd();
        p.WaitForExit();
        Console.Write(text);
        return p.ExitCode;
      }
    }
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


# ---------------------------------------------------------------------------------------------------
# Ollama stub: Runtime_Manifest + signed stub setup
# ---------------------------------------------------------------------------------------------------

RUNTIME_PATH = "/runtime-installers/ollama/"
OLLAMA_TAG = "v0.0.0-e2e"
OLLAMA_SETUP_NAME = f"OllamaSetup-{OLLAMA_TAG}.exe"

# One executable with three roles, chosen by its file name and first argument (the signed setup is copied as
# the fake app, so no second program is compiled):
#   * OllamaSetup-*.exe        the setup: records its arguments and the OLLAMA_* environment, requires the
#                              %LOCALAPPDATA%\Ollama\upgraded marker (exit 3 without it), starts a long-running
#                              child ("--sleep"), installs the fake app in %LOCALAPPDATA%\Programs\Ollama and
#                              starts it, then exits with OLLAMA_STUB_EXIT (default 0).
#   * "ollama app.exe"         the fake app: answers GET /api/version on OLLAMA_HOST (default 127.0.0.1:11434).
#   * unins000.exe             the fake uninstaller (a copy of the setup): records its arguments and deletes the fake
#                              app; exit 5 when the app is still running (so cannot be deleted).
#   * --sleep                  the child that must keep running after the setup exits (10 minutes at most).
# Compiled with the in-box C# 5 compiler of Windows PowerShell: no interpolation, no ``?.``.
_OLLAMA_STUB = """using System;
using System.Collections;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Text;
using System.Threading;

class OllamaStub {
  static void Record(string line) {
    string log = Environment.GetEnvironmentVariable("OLLAMA_STUB_LOG");
    if (!string.IsNullOrEmpty(log)) File.AppendAllText(log, line + "\\n");
  }

  static Process Launch(string file, string arguments) {
    ProcessStartInfo info = new ProcessStartInfo(file, arguments);
    info.UseShellExecute = false;
    info.CreateNoWindow = true;
    return Process.Start(info);
  }

  static int Main(string[] a) {
    string self = Assembly.GetExecutingAssembly().Location;
    string name = Path.GetFileName(self);
    if (a.Length > 0 && a[0] == "--sleep") {
      Thread.Sleep(600000);
      return 0;
    }
    if (string.Equals(name, "ollama app.exe", StringComparison.OrdinalIgnoreCase)) return Serve(a);
    if (string.Equals(name, "unins000.exe", StringComparison.OrdinalIgnoreCase)) return Remove(a, self);

    Record("setup args=" + string.Join(" ", a));
    foreach (DictionaryEntry e in Environment.GetEnvironmentVariables()) {
      string key = (string) e.Key;
      if (key.StartsWith("OLLAMA_") || key == "LOCALAPPDATA") Record("setup env " + key + "=" + e.Value);
    }
    string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
    bool marker = File.Exists(Path.Combine(local, "Ollama\\\\upgraded"));
    Record("setup marker=" + (marker ? "present" : "missing"));
    if (!marker) return 3;

    int forced;
    if (int.TryParse(Environment.GetEnvironmentVariable("OLLAMA_STUB_EXIT"), out forced) && forced != 0) {
      Record("setup exit=" + forced);
      return forced;
    }

    // The child runs from its own copy: a running image cannot be deleted, and the installer must be able to
    // remove the temporary folder that holds this setup while the child is still alive.
    string childDir = Path.Combine(local, "stub-child");
    Directory.CreateDirectory(childDir);
    string sleeper = Path.Combine(childDir, "sleeper.exe");
    File.Copy(self, sleeper, true);
    Process child = Launch(sleeper, "--sleep");
    Record("setup child=" + child.Id);
    string dir = Path.Combine(local, "Programs\\\\Ollama");
    Directory.CreateDirectory(dir);
    string app = Path.Combine(dir, "ollama app.exe");
    File.Copy(self, app, true);
    File.Copy(self, Path.Combine(dir, "unins000.exe"), true);
    Process started = Launch(app, "");
    Record("setup app=" + started.Id);
    return 0;
  }

  // The fake uninstaller: deleting the app fails while it still runs, which proves the installer stopped it.
  static int Remove(string[] a, string self) {
    Record("uninstall args=" + string.Join(" ", a));
    string app = Path.Combine(Path.GetDirectoryName(self), "ollama app.exe");
    try {
      File.Delete(app);
      Record("uninstall app=deleted");
      return 0;
    } catch (Exception) {
      Record("uninstall app=locked");
      return 5;
    }
  }

  static int Serve(string[] a) {
    Record("app args=" + string.Join(" ", a));
    Record("app env OLLAMA_MAX_LOADED_MODELS=" + Environment.GetEnvironmentVariable("OLLAMA_MAX_LOADED_MODELS"));
    string host = Environment.GetEnvironmentVariable("OLLAMA_HOST");
    if (string.IsNullOrEmpty(host)) host = "127.0.0.1:11434";
    host = host.Replace("http://", "").TrimEnd('/');
    if (host.IndexOf(':') < 0) host = host + ":11434";
    // What the tuning cases check: the variables this process inherited, and its pid.
    Record("app env OLLAMA_LLM_LIBRARY=" + Environment.GetEnvironmentVariable("OLLAMA_LLM_LIBRARY"));
    Record("app env CUDA_CACHE_MAXSIZE=" + Environment.GetEnvironmentVariable("CUDA_CACHE_MAXSIZE"));
    Record("app env OLLAMA_KEEP_ALIVE=" + Environment.GetEnvironmentVariable("OLLAMA_KEEP_ALIVE"));
    Record("app pid=" + Process.GetCurrentProcess().Id);
    string loadedText = Environment.GetEnvironmentVariable("OLLAMA_STUB_LOADED");
    if (!string.IsNullOrEmpty(loadedText)) loadedNames = loadedText.Split(',');
    string modelText = Environment.GetEnvironmentVariable("OLLAMA_STUB_MODELS");
    if (!string.IsNullOrEmpty(modelText)) modelEntries = modelText.Split(';');
    int.TryParse(Environment.GetEnvironmentVariable("OLLAMA_STUB_GENERATE_DELAY_MS"), out generateDelay);
    HttpListener listener = new HttpListener();
    listener.Prefixes.Add("http://" + host + "/");
    listener.Start();
    while (true) {
      HttpListenerContext context = listener.GetContext();
      ThreadPool.QueueUserWorkItem(Handle, context);
    }
  }

  // The fake Ollama API. OLLAMA_STUB_MODELS is "name,size,capability;name,size,capability" for /api/tags and
  // /api/show, OLLAMA_STUB_LOADED is "name,name" for /api/ps, OLLAMA_STUB_GENERATE_DELAY_MS delays the first chunk.
  // Every request is recorded as "api METHOD /path" (and " keep_alive=0" for an unload).
  static string[] loadedNames = new string[0];
  static string[] modelEntries = new string[0];
  static int generateDelay = 0;

  static string Q(string text) { return '"' + text + '"'; }

  static void Handle(object state) {
    HttpListenerContext context = (HttpListenerContext) state;
    try {
      string path = context.Request.Url.AbsolutePath;
      string request = "";
      if (context.Request.HttpMethod == "POST") {
        using (StreamReader reader = new StreamReader(context.Request.InputStream, Encoding.UTF8)) request = reader.ReadToEnd();
      }
      bool unload = request.IndexOf("\\"keep_alive\\":0") >= 0;
      Record("api " + context.Request.HttpMethod + " " + path + (unload ? " keep_alive=0" : ""));
      string json = "{\\"version\\":\\"0.0.0-e2e\\"}";
      if (path == "/api/ps") {
        StringBuilder list = new StringBuilder();
        foreach (string name in loadedNames) {
          if (list.Length > 0) list.Append(',');
          list.Append("{\\"name\\":").Append(Q(name)).Append('}');
        }
        json = "{\\"models\\":[" + list + "]}";
      } else if (path == "/api/tags") {
        StringBuilder list = new StringBuilder();
        foreach (string entry in modelEntries) {
          string[] parts = entry.Split(',');
          if (parts.Length < 3) continue;
          if (list.Length > 0) list.Append(',');
          list.Append("{\\"name\\":").Append(Q(parts[0])).Append(",\\"size\\":").Append(parts[1]).Append('}');
        }
        json = "{\\"models\\":[" + list + "]}";
      } else if (path == "/api/show") {
        string capability = "completion";
        int at = request.IndexOf("\\"model\\":\\"");
        if (at >= 0) {
          string rest = request.Substring(at + 9);
          string model = rest.Substring(0, rest.IndexOf('"'));
          foreach (string entry in modelEntries) {
            string[] parts = entry.Split(',');
            if (parts.Length >= 3 && parts[0] == model) capability = parts[2];
          }
        }
        json = "{\\"capabilities\\":[" + Q(capability) + "]}";
      } else if (path == "/api/generate") {
        if (unload) {
          json = "{\\"done\\":true}";
        } else {
          if (generateDelay > 0) Thread.Sleep(generateDelay);
          context.Response.ContentType = "application/x-ndjson";
          context.Response.SendChunked = true;
          byte[] first = Encoding.UTF8.GetBytes("{\\"response\\":\\"a\\",\\"done\\":false}\\n");
          context.Response.OutputStream.Write(first, 0, first.Length);
          context.Response.OutputStream.Flush();
          byte[] last = Encoding.UTF8.GetBytes("{\\"response\\":\\"\\",\\"done\\":true}\\n");
          context.Response.OutputStream.Write(last, 0, last.Length);
          context.Response.Close();
          return;
        }
      }
      byte[] body = Encoding.UTF8.GetBytes(json);
      context.Response.ContentType = "application/json";
      context.Response.ContentLength64 = body.Length;
      context.Response.OutputStream.Write(body, 0, body.Length);
      context.Response.Close();
    } catch (Exception) {
      try { context.Response.Abort(); } catch (Exception) { }
    }
  }
}
"""


@dataclass
class CodeSigning:
    """A throwaway root and a code-signing certificate whose subject starts with ``CN=Ollama Inc.,``."""

    root_crt: Path
    root_sha1: str  # Windows thumbprint of the root, uppercase hex
    pfx: Path  # leaf certificate and key, no password


def generate_code_signing(folder: Path) -> CodeSigning:
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import rsa  # noqa: PLC0415
    from cryptography.hazmat.primitives.serialization import pkcs12  # noqa: PLC0415
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # noqa: PLC0415

    now = datetime.now(timezone.utc)
    root_key = rsa.generate_private_key(65537, 2048)
    leaf_key = rsa.generate_private_key(65537, 2048)
    root_name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Pleiades E2E"),
                           x509.NameAttribute(NameOID.COMMON_NAME, "Pleiades E2E Code Signing Root")])
    # DER order is most significant first; Windows prints it reversed: "CN=Ollama Inc., O=Pleiades E2E, C=US".
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
                           x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Pleiades E2E"),
                           x509.NameAttribute(NameOID.COMMON_NAME, "Ollama Inc.")])

    def usage(*, ca: bool) -> x509.KeyUsage:
        return x509.KeyUsage(digital_signature=not ca, content_commitment=False, key_encipherment=False,
                             data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                             encipher_only=False, decipher_only=False)

    root = (x509.CertificateBuilder().subject_name(root_name).issuer_name(root_name)
            .public_key(root_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(usage(ca=True), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(root_key.public_key()), critical=False)
            .sign(root_key, hashes.SHA256()))
    leaf = (x509.CertificateBuilder().subject_name(leaf_name).issuer_name(root_name)
            .public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=2))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(usage(ca=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(root_key.public_key()), critical=False)
            .sign(root_key, hashes.SHA256()))
    root_crt = folder / "ollama-signing-root.crt"
    root_crt.write_bytes(root.public_bytes(serialization.Encoding.PEM))
    pfx = folder / "ollama-signing.pfx"
    pfx.write_bytes(pkcs12.serialize_key_and_certificates(b"e2e", leaf_key, leaf, [root],
                                                          serialization.NoEncryption()))
    return CodeSigning(root_crt, root.fingerprint(hashes.SHA1()).hex().upper(), pfx)


def trust_signing_root(exe: str, signing: CodeSigning) -> bool:
    """Add the signing root to CurrentUser\\Root (the confirmation dialog is answered by posting to this process only)."""
    if boot.windows_store_has(exe, signing.root_sha1):
        boot.windows_store_remove(signing.root_sha1)
    add = ("$s=[Security.Cryptography.X509Certificates.X509Store]::new('Root','CurrentUser');$s.Open('ReadWrite');"
           f"$s.Add([Security.Cryptography.X509Certificates.X509Certificate2]::new('{signing.root_crt}'));$s.Close()")
    boot.run_windows(exe, add, dict(os.environ), "yes")
    return boot.windows_store_has(exe, signing.root_sha1)


def untrust_signing_root(exe: str, signing: CodeSigning) -> None:
    if boot.windows_store_has(exe, signing.root_sha1):
        boot.windows_store_remove(signing.root_sha1)


@dataclass
class RuntimeInstaller:
    """The signed stub setup and the Runtime_Manifest that describes it."""

    file: str
    data: bytes
    manifest: dict


def build_runtime_manifest(file: str, data: bytes, *, sha256: str | None = None) -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"runtime": "ollama", "platform": "windows-x64", "tag": OLLAMA_TAG, "file": file, "size": len(data),
            "sha256": sha256 or hashlib.sha256(data).hexdigest(), "published_at": now, "fetched_at": now}


def build_ollama_setup(tmp: Path, signing: CodeSigning, *, sign: bool = True) -> RuntimeInstaller | str:
    """Compile the stub with Add-Type in Windows PowerShell and sign it (``sign=False``: an unsigned copy).

    Returns a reason (str) when it cannot be built. The signature is not verified here: it is Valid only
    while the signing root is in CurrentUser\\Root, but the signer subject is checked.
    """
    ps = shutil.which("powershell.exe")
    if not ps:
        return "powershell.exe not found (needed to compile the Ollama stub)"
    source = tmp / "ollama-stub.cs"
    exe = tmp / OLLAMA_SETUP_NAME
    source.write_text(_OLLAMA_STUB, "utf-8")
    script = f"Add-Type -Path '{source}' -OutputType ConsoleApplication -OutputAssembly '{exe}'"
    if sign:
        script += (f";$c=[Security.Cryptography.X509Certificates.X509Certificate2]::new('{signing.pfx}');"
                   f"$r=Set-AuthenticodeSignature -FilePath '{exe}' -Certificate $c -HashAlgorithm SHA256;"
                   "$sig=Get-AuthenticodeSignature -LiteralPath '" + str(exe) + "';"
                   "'SIGNER=' + $sig.SignerCertificate.Subject")
    # PSModulePath inherited from PowerShell 7 hides the Security module of Windows PowerShell: let it rebuild its own.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    done = subprocess.run([ps, "-NoProfile", "-Command", script], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=180, env=env)
    if done.returncode != 0 or not exe.is_file():
        return "cannot build the Ollama stub: " + (done.stdout + done.stderr).strip()[-300:]
    if sign:
        signer = next((line[7:].strip() for line in done.stdout.splitlines() if line.startswith("SIGNER=")), "")
        if not signer.startswith("CN=Ollama Inc.,"):
            return f"the Ollama stub was not signed with the expected subject (got {signer!r})"
    data = exe.read_bytes()
    return RuntimeInstaller(OLLAMA_SETUP_NAME, data, build_runtime_manifest(OLLAMA_SETUP_NAME, data))


def pe_subsystem(path: Path) -> int:
    """Subsystem field of a PE file: 2 = Windows GUI (no console window), 3 = Windows console."""
    data = path.read_bytes()[:4096]
    pe = int.from_bytes(data[0x3C:0x40], "little")
    if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0":
        return -1
    return int.from_bytes(data[pe + 24 + 68:pe + 24 + 70], "little")  # optional header offset 68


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
    # The windowless twin (pythonw.exe in the real bundle) is the same stub built for the GUI subsystem.
    exew = tmp / "pleiades-workerw.exe"
    source.write_text(_WINDOWS_STUB.replace("@CODE@", sec.good_code).replace("@TOKEN@", sec.token), "utf-8")
    ps = shutil.which("powershell.exe")
    if not ps:
        return "powershell.exe not found (needed to compile the stub)"
    for target, kind in ((exe, "ConsoleApplication"), (exew, "WindowsApplication")):
        done = subprocess.run(
            [ps, "-NoProfile", "-Command",
             f"Add-Type -Path '{source}' -OutputType {kind} -OutputAssembly '{target}'"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120,
        )
        if done.returncode != 0 or not target.is_file():
            return f"cannot compile the stub {target.name}: " + (done.stdout + done.stderr).strip()[-200:]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(exe, "python/pleiades-worker.exe")
        archive.write(exew, "python/pleiades-workerw.exe")
    return f"pleiades-worker-{version}-windows-x64.zip", buffer.getvalue()


# ---------------------------------------------------------------------------------------------------
# HTTPS server
# ---------------------------------------------------------------------------------------------------


class InstallerServer:
    """Serves the files of the worker port. ``corrupt`` flips one byte of every bundle download."""

    def __init__(self, pki, bind: str, bundles: dict[str, bytes], runtime: RuntimeInstaller | None = None) -> None:
        from server.workers.install import render_installer  # noqa: PLC0415

        self.corrupt = False
        # Ollama routes (only when ``runtime`` is given): ``runtime_missing`` answers 404 on both,
        # ``runtime_sha256`` replaces the SHA-256 in the manifest, ``runtime`` itself can be swapped per case.
        self.runtime = runtime
        self.runtime_missing = False
        self.runtime_sha256: str | None = None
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
                elif self.path.startswith(RUNTIME_PATH):
                    runtime = server.runtime
                    name = self.path[len(RUNTIME_PATH):]
                    if runtime is None or server.runtime_missing:
                        self.send_error(404)
                        return
                    if name == "manifest.json":
                        body = json.dumps({**runtime.manifest, **(
                            {"sha256": server.runtime_sha256} if server.runtime_sha256 else {})}).encode()
                    elif name == runtime.file:
                        body = runtime.data
                    else:
                        self.send_error(404)
                        return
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


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), 0.5).close()
        return True
    except OSError:
        return False


def kill_under(folder: Path) -> None:
    """Stop only the processes whose image lives under ``folder`` (the test's own LOCALAPPDATA), never any other."""
    ps_capture("powershell.exe",
               "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and "
               f"$_.ExecutablePath.StartsWith('{folder}\\', [StringComparison]::OrdinalIgnoreCase) }} | "
               "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")


def pid_alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL, timeout=30).stdout
    return str(pid) in out.split()


def user_max_loaded() -> str:
    """The persistent (HKCU) value of OLLAMA_MAX_LOADED_MODELS: the installer writes it, the test puts it back."""
    return ps_capture("powershell.exe", "[Environment]::GetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS','User')")


def set_user_max_loaded(value: str) -> None:
    arg = f"'{value}'" if value else "$null"
    ps_capture("powershell.exe", f"[Environment]::SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS',{arg},'User')")


TUNING_VARIABLES = ("OLLAMA_LLM_LIBRARY", "CUDA_CACHE_MAXSIZE", "OLLAMA_KEEP_ALIVE", "OLLAMA_MAX_LOADED_MODELS")


def tuning_values(scope: str) -> dict[str, str]:
    """The persistent value of every Tuning_Variable that has one, in ``User`` (HKCU) or ``Machine`` scope."""
    names = ",".join(f"'{name}'" for name in TUNING_VARIABLES)
    out = ps_capture("powershell.exe", f"$r=@{{}};foreach($n in {names}){{$v=[Environment]::GetEnvironmentVariable($n,'{scope}');"
                                       "if($v){$r[$n]=$v}};$r|ConvertTo-Json -Compress")
    return json.loads(out) if out else {}


def set_user_tuning_values(values: dict[str, str]) -> None:
    """Make the persistent user value of every Tuning_Variable exactly ``values`` (a missing name is deleted)."""
    parts = []
    for name in TUNING_VARIABLES:
        value = values.get(name)
        arg = "'" + value.replace("'", "''") + "'" if value else "$null"
        parts.append(f"[Environment]::SetEnvironmentVariable('{name}',{arg},'User')")
    ps_capture("powershell.exe", ";".join(parts))


def is_elevated() -> bool:
    return ps_capture("powershell.exe", "([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]"
                                        "::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)") == "True"


class _VersionHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        body = b'{"version":"0.0.0-answering"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        return


def ollama_cases(rep: Report, sec: Secrets, server, tmp: Path, label: str, exe: str, script: Path,
                 base_env: dict[str, str], local: Path, root: Path, unsigned: RuntimeInstaller | None) -> None:
    """The Ollama step of the installer (3.1, 3.2, 3.5, 3.6, 3.9, 3.10, 3.12, 3.13, 3.14, 3.16, 3.18).

    Isolation: LOCALAPPDATA and TEMP are test folders, so the real ``%LOCALAPPDATA%\\Programs\\Ollama`` is never
    read or written. ``OLLAMA_URL`` and ``PLEIADES_VLLM_URL`` point to unused ports, so the pre-install probe never
    sees the real Ollama. Only the poll after the setup is fixed at 127.0.0.1:11434: when something (a real
    Ollama) already answers there, the fake app listens on a free port instead and the "answers" check is weak
    (the fresh case still checks every other behaviour). The persistent OLLAMA_MAX_LOADED_MODELS of the user is
    saved and put back. Processes are stopped only when their image is under the test LOCALAPPDATA.
    """
    names = ("fresh", "wrong-hash", "unsigned", "setup-exit-1", "store-404", "no-ollama", "already-answering",
             "remove-needs-uninstall", "remove-ollama", "remove-ollama-absent", "uninstall-keeps-ollama")
    if server.runtime is None or unsigned is None:
        for case in names:
            rep.record(f"{label}/ollama-{case}", "SKIP", "the signed Ollama stub could not be built")
        return
    temp = tmp / f"{label}-temp"
    log = tmp / f"{label}-ollama.log"
    original = user_max_loaded()
    real_port_busy = port_open(11434)
    signed = server.runtime
    unused = free_port()
    answering = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _VersionHandler)
    threading.Thread(target=answering.serve_forever, daemon=True).start()

    def reset() -> None:
        kill_under(local)
        for folder in (local / "Programs", local / "Ollama", local / "stub-child"):
            shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True)
        log.unlink(missing_ok=True)
        remove_task("powershell.exe")

    def run_case(extra_env: dict[str, str], runtime_url: str, extra_args: str = "",
                 fresh: bool = True) -> tuple[int, str, list[str]]:
        if fresh:
            reset()
        env = {k: v for k, v in base_env.items() if not k.upper().startswith("OLLAMA_")}
        env.update(TEMP=str(temp), TMP=str(temp), OLLAMA_URL=runtime_url,
                   PLEIADES_VLLM_URL=f"http://127.0.0.1:{unused}", OLLAMA_STUB_LOG=str(log), **extra_env)
        env.pop("PLEIADES_CODE", None)
        start = len(server.requests)
        out_file = tmp / f"{label}-ollama-out.txt"
        # Output goes to a file, not a pipe: the stub's child and app keep the inherited handle open.
        with out_file.open("wb") as sink:
            proc = subprocess.Popen(
                [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-OutputFormat", "Text", "-EncodedCommand",
                 boot._encode(f"$ProgressPreference='SilentlyContinue';& '{script}' {extra_args}")],
                stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env)
            answerer = boot.DialogAnswerer(proc.pid, "yes")
            answerer.start()
            try:
                code = proc.wait(timeout=CASE_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                code = -1
            finally:
                answerer.stop()
        out = boot.decode_clixml(out_file.read_text("utf-8", errors="replace"))
        if code == -1:
            out += "\n[timeout]"
        return code, out, server.requests[start:]

    def log_lines() -> list[str]:
        return log.read_text("utf-8", errors="replace").splitlines() if log.exists() else []

    def worker_kept() -> bool:
        return (root / "app" / "python" / "pleiades-worker.exe").is_file() and (root / "gateway" / "worker.token").exists()

    def temp_clean() -> bool:
        return not any(temp.glob("pleiades-ollama-*"))

    def no_setup() -> bool:
        return not any(line.startswith("setup args=") for line in log_lines())

    def no_ollama_files() -> bool:
        return not (local / "Programs" / "Ollama").exists() and not (local / "Ollama" / "upgraded").exists()

    def fetched_runtime(requests: list[str]) -> bool:
        return any(r.startswith(RUNTIME_PATH) for r in requests)

    try:
        # --- fresh install ---------------------------------------------------------------------------
        fake_env = {} if not real_port_busy else {"OLLAMA_HOST": f"127.0.0.1:{free_port()}"}
        code, out, requests = run_case(fake_env, f"http://127.0.0.1:{unused}")
        deadline = datetime.now() + timedelta(seconds=20)
        while datetime.now() < deadline and not any(x.startswith("app env OLLAMA_MAX_LOADED_MODELS=") for x in log_lines()):
            threading.Event().wait(0.5)
        lines = log_lines()
        child = next((int(x.split("=", 1)[1]) for x in lines if x.startswith("setup child=")), 0)
        marker_in_setup = "setup marker=present" in lines
        persistent = user_max_loaded()
        rep.check(f"{label}/ollama-fresh", [
            ("exit code 0", code == 0),
            ("the setup ran with the silent flags", any(x.startswith("setup args=/VERYSILENT") for x in lines)),
            ("the upgraded marker existed during the setup", marker_in_setup),
            ("the installer returned while the setup's child process still runs", child > 0 and pid_alive(child)),
            # The variable is no longer written before the setup: the Variable_Plan writes it after (tuning-* cases).
            ("OLLAMA_MAX_LOADED_MODELS not set before the setup", "setup env OLLAMA_MAX_LOADED_MODELS=1" not in lines),
            ("persistent environment untouched (the stub CLI gives no tuning plan)", persistent == original),
            ("manifest and installer downloaded from the test Gateway",
             f"{RUNTIME_PATH}manifest.json" in requests and f"{RUNTIME_PATH}{signed.file}" in requests),
            ("temporary folder removed", temp_clean()),
            ("marker removed", not (local / "Ollama" / "upgraded").exists()),
            ("Ollama reported running", "is installed and running" in out),
            ("worker still installed", worker_kept()),
        ], out, sec)
        if real_port_busy:
            rep.record(f"{label}/ollama-fresh", "NOTE",
                       "a real Ollama answers on 127.0.0.1:11434: the fake app used another port, so 'answers' is not "
                       "proved by this run")
        kill_under(local)
        set_user_max_loaded(original)

        # --- wrong hash --------------------------------------------------------------------------------
        server.runtime_sha256 = "0" * 64
        code, out, requests = run_case({}, f"http://127.0.0.1:{unused}")
        server.runtime_sha256 = None
        rep.check(f"{label}/ollama-wrong-hash", [
            ("exit code 0 (worker installation untouched)", code == 0),
            ("SHA-256 mismatch reported", "SHA-256 mismatch" in out and "Ollama was not installed" in out),
            ("manual instructions shown", "https://ollama.com/download" in out),
            ("the setup never ran", no_setup()),
            ("temporary folder removed", temp_clean()),
            ("no marker and no Ollama files", no_ollama_files()),
            ("persistent environment untouched", user_max_loaded() == original),
            ("worker still installed", worker_kept()),
        ], out, sec)

        # --- unsigned stub ------------------------------------------------------------------------------
        server.runtime = unsigned
        code, out, requests = run_case({}, f"http://127.0.0.1:{unused}")
        server.runtime = signed
        rep.check(f"{label}/ollama-unsigned", [
            ("exit code 0 (worker installation untouched)", code == 0),
            ("signature refusal reported", "signature is not valid" in out and "The file was deleted" in out),
            ("manual instructions shown", "https://ollama.com/download" in out),
            ("the setup never ran", no_setup()),
            ("temporary folder removed", temp_clean()),
            ("no marker and no Ollama files", no_ollama_files()),
            ("persistent environment untouched", user_max_loaded() == original),
            ("worker still installed", worker_kept()),
        ], out, sec)

        # --- setup exit code 1 --------------------------------------------------------------------------
        code, out, requests = run_case({"OLLAMA_STUB_EXIT": "1"}, f"http://127.0.0.1:{unused}")
        set_user_max_loaded(original)
        rep.check(f"{label}/ollama-setup-exit-1", [
            ("exit code 0 (worker installation untouched)", code == 0),
            ("the setup exit code reported", "the setup exited with code 1" in out),
            ("manual instructions shown", "https://ollama.com/download" in out),
            ("the setup did run", any(x.startswith("setup args=") for x in log_lines())),
            ("temporary folder removed", temp_clean()),
            ("marker removed", not (local / "Ollama" / "upgraded").exists()),
            ("worker still installed", worker_kept()),
        ], out, sec)

        # --- 404 from the store -------------------------------------------------------------------------
        server.runtime_missing = True
        code, out, requests = run_case({}, f"http://127.0.0.1:{unused}")
        server.runtime_missing = False
        rep.check(f"{label}/ollama-store-404", [
            ("exit code 0 (worker installation untouched)", code == 0),
            ("cause and manual instructions shown", "Ollama was not installed" in out and "404" in out
             and "https://ollama.com/download" in out),
            ("the setup never ran", no_setup()),
            ("temporary folder removed", temp_clean()),
            ("no marker and no Ollama files", no_ollama_files()),
            ("persistent environment untouched", user_max_loaded() == original),
            ("worker still installed", worker_kept()),
        ], out, sec)

        # --- -NoOllama ----------------------------------------------------------------------------------
        code, out, requests = run_case({}, f"http://127.0.0.1:{unused}", "-NoOllama")
        rep.check(f"{label}/ollama-no-ollama", [
            ("exit code 0", code == 0),
            ("skip reported", "Ollama was skipped (-NoOllama)" in out),
            ("nothing fetched from the Ollama store", not fetched_runtime(requests)),
            ("the setup never ran", no_setup()),
            ("no marker and no Ollama files", no_ollama_files()),
            ("worker still installed", worker_kept()),
        ], out, sec)

        # --- Ollama already answering -------------------------------------------------------------------
        code, out, requests = run_case({}, f"http://127.0.0.1:{answering.server_address[1]}")
        rep.check(f"{label}/ollama-already-answering", [
            ("exit code 0", code == 0),
            ("left alone, reported", "A local runtime already answers; Ollama was not touched." in out),
            ("nothing downloaded from the Ollama store", not fetched_runtime(requests)),
            ("the setup never ran", no_setup()),
            ("no marker and no Ollama files", no_ollama_files()),
            ("persistent environment untouched", user_max_loaded() == original),
            ("worker still installed", worker_kept()),
        ], out, sec)

        # --- -RemoveOllama ------------------------------------------------------------------------------
        # The user profile is a test folder too: the "models" file below stands for %USERPROFILE%\.ollama.
        profile = tmp / f"{label}-userprofile"
        models = profile / ".ollama" / "models" / "blobs" / "sha256-e2e"
        profile_env = {"USERPROFILE": str(profile)}

        def install_with_stub() -> tuple[int, str]:
            code_, out_, _ = run_case(fake_env, f"http://127.0.0.1:{unused}")
            deadline_ = datetime.now() + timedelta(seconds=20)
            while datetime.now() < deadline_ and not any(
                    x.startswith("app env OLLAMA_MAX_LOADED_MODELS=") for x in log_lines()):
                threading.Event().wait(0.5)
            models.parent.mkdir(parents=True, exist_ok=True)
            models.write_bytes(b"model data")
            return code_, out_

        def app_pid() -> int:
            return next((int(x.split("=", 1)[1]) for x in log_lines() if x.startswith("setup app=")), 0)

        # Alone, the switch is refused and nothing changes.
        code, out, requests = run_case({}, f"http://127.0.0.1:{unused}", "-RemoveOllama")
        rep.check(f"{label}/ollama-remove-needs-uninstall", [
            ("non-zero exit code", code != 0),
            ("clear message", "-RemoveOllama only works together with -Uninstall or -Unregister" in out),
            ("nothing fetched", not requests),
            ("the setup never ran", no_setup()),
            ("no Ollama files", no_ollama_files()),
        ], out, sec)

        # Uninstall + RemoveOllama: the app is stopped, the uninstaller runs, the variable goes, data stays.
        install_code, install_out = install_with_stub()
        pid = app_pid()
        persistent_before = user_max_loaded()
        code, out, requests = run_case(profile_env, f"http://127.0.0.1:{unused}", "-Uninstall -RemoveOllama", fresh=False)
        lines = log_lines()
        rep.check(f"{label}/ollama-remove-ollama", [
            ("the installation before it worked", install_code == 0 and pid > 0 and persistent_before == original),
            ("exit code 0", code == 0),
            ("worker removed", not (root / "app").exists() and task_state(exe) == "absent"),
            ("registration kept", (root / "gateway" / "worker.token").exists()),
            ("the uninstaller ran with the silent flags",
             "uninstall args=/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" in lines),
            ("the app was stopped before the uninstaller (its file could be deleted)", "uninstall app=deleted" in lines),
            ("the fake app process is gone", not pid_alive(pid)),
            ("removal reported", "Ollama was removed." in out),
            ("a variable that is not in the Tuning_Record is not removed (3.6)", user_max_loaded() == original),
            ("models and user data kept", models.is_file() and models.read_bytes() == b"model data"),
            ("nothing fetched from the Ollama store", not fetched_runtime(requests)),
        ], out, sec)
        kill_under(local)
        set_user_max_loaded(original)
        shutil.rmtree(profile, ignore_errors=True)

        # Ollama not installed: a clear message, the rest finishes normally.
        set_user_max_loaded("1")
        code, out, requests = run_case(profile_env, f"http://127.0.0.1:{unused}", "-Uninstall -RemoveOllama")
        rep.check(f"{label}/ollama-remove-ollama-absent", [
            ("exit code 0", code == 0),
            ("clear message", "Ollama is not installed for this user" in out),
            ("worker uninstalled", "The Pleiades worker was uninstalled." in out and not (root / "app").exists()),
            ("no uninstaller ran", not any(x.startswith("uninstall args=") for x in log_lines())),
            ("a variable that is not in the Tuning_Record is not removed (3.6)", user_max_loaded() == "1"),
        ], out, sec)
        set_user_max_loaded(original)

        # -Uninstall without the switch leaves Ollama alone.
        install_code, install_out = install_with_stub()
        pid = app_pid()
        code, out, requests = run_case(profile_env, f"http://127.0.0.1:{unused}", "-Uninstall", fresh=False)
        rep.check(f"{label}/ollama-uninstall-keeps-ollama", [
            ("the installation before it worked", install_code == 0 and pid > 0),
            ("exit code 0", code == 0),
            ("worker removed", not (root / "app").exists()),
            ("the uninstaller never ran", not any(x.startswith("uninstall args=") for x in log_lines())),
            ("the fake app still runs", pid_alive(pid)),
            ("Ollama files kept", (local / "Programs" / "Ollama" / "ollama app.exe").is_file()),
            ("OLLAMA_MAX_LOADED_MODELS kept", user_max_loaded() == original),
            ("models and user data kept", models.is_file()),
        ], out, sec)
        shutil.rmtree(profile, ignore_errors=True)
    finally:
        server.runtime = signed
        server.runtime_missing = False
        server.runtime_sha256 = None
        answering.shutdown()
        answering.server_close()
        kill_under(local)
        remove_task("powershell.exe")
        set_user_max_loaded(original)


# A stub nvidia-smi: E2E_SMI_CAPS holds the compute_cap values to print (space separated), E2E_SMI_FAIL makes it fail.
_SMI_STUB = ("@echo off\r\nif defined E2E_SMI_FAIL (\r\n  echo NVIDIA-SMI has failed 1>&2\r\n  exit /b 2\r\n)\r\n"
             "for %%c in (%E2E_SMI_CAPS%) do echo %%c\r\n")
TUNING_CASES = ("v12", "below-12", "no-cuda-v12", "smi-fails", "smi-no-compute-cap", "no-nvidia-smi", "existing-kept",
                "restart-probe", "cannot-stop", "probe-skipped-loaded", "probe-slow", "uninstall",
                "uninstall-remove-ollama", "defender-no-elevation", "unregister")
EXPECTED_ALL = {"OLLAMA_LLM_LIBRARY": "cuda_v12", "CUDA_CACHE_MAXSIZE": "4294967296", "OLLAMA_KEEP_ALIVE": "-1",
                "OLLAMA_MAX_LOADED_MODELS": "1"}
EXPECTED_GPU = {"OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_MAX_LOADED_MODELS": "1"}


def tuning_cases(rep: Report, sec: Secrets, server, tmp: Path, label: str, exe: str, script: Path,
                 base_env: dict[str, str], local: Path, root: Path) -> None:
    """The Ollama tuning of the installer (spec worker-ollama-runtime-tuning, Requirements 2, 3, 4, 13 and 15.5).

    Stubs: ``nvidia-smi`` (a .cmd first on PATH), the Ollama folder (copies of the signed Ollama stub as ``ollama app.exe``
    with or without ``lib\\ollama\\cuda_v12``) and a fake Ollama (the same stub, running) that answers ``/api/version``,
    ``/api/tags``, ``/api/show``, ``/api/ps`` and ``/api/generate`` and records every request. The hidden ``tuning-*``
    commands of the stub worker CLI run the real Python CLI of this repository.

    WARNING: these cases write the persistent (HKCU) user variables of the four Tuning_Variables. They are saved first
    and put back at the end. The cases start a fake Ollama on 127.0.0.1:11434 (a fixed address of the installer), so
    all of them are skipped when something already answers there, when a Tuning_Variable is set for the whole machine,
    and the defender case is skipped in an elevated session (the installer would change the real Defender).
    """
    def skip_all(reason: str) -> None:
        for case in TUNING_CASES:
            rep.record(f"{label}/tuning-{case}", "SKIP", reason)

    if server.runtime is None:
        return skip_all("the signed Ollama stub could not be built")
    if port_open(11434):
        return skip_all("something answers on 127.0.0.1:11434 (a real Ollama?): the fake Ollama needs that address")
    machine = tuning_values("Machine")
    if machine:
        return skip_all("a Tuning_Variable is set for the whole machine: " + ", ".join(sorted(machine)))

    saved = tuning_values("User")
    temp = tmp / f"{label}-tuning-temp"
    bin_dir = tmp / f"{label}-tuning-bin"
    other = tmp / f"{label}-tuning-other-ollama"
    stub_log = tmp / f"{label}-tuning.log"
    ollama_dir = local / "Programs" / "Ollama"
    record_file = root / "gateway" / "tuning.json"
    models = "big:8b,5000,completion;embed:1b,100,embedding;x-cloud,1,completion;small:1b,900,completion"
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "nvidia-smi.cmd").write_bytes(_SMI_STUB.encode("ascii"))
    fakes: list[subprocess.Popen] = []

    def make_env(extra: dict[str, str], smi: bool = True) -> dict[str, str]:
        env = {k: v for k, v in base_env.items() if not k.upper().startswith("OLLAMA_") and k.upper() != "CUDA_CACHE_MAXSIZE"}
        env.pop("PLEIADES_CODE", None)
        path = env.get("PATH", os.environ.get("PATH", ""))
        env.update(TEMP=str(temp), TMP=str(temp), PATH=(str(bin_dir) + os.pathsep + path) if smi else path,
                   OLLAMA_STUB_LOG=str(stub_log), OLLAMA_STUB_MODELS=models, E2E_SMI_CAPS="12.0",
                   PLEIADES_E2E_PYTHON=sys.executable, PLEIADES_E2E_WORKER_SRC=str(ROOT / "worker"))
        env.update(extra)
        return env

    def run(extra_args: str = "", extra_env: dict[str, str] | None = None, smi: bool = True) -> tuple[int, str]:
        out_file = tmp / f"{label}-tuning-out.txt"
        with out_file.open("wb") as sink:  # a file, not a pipe: the fake Ollama keeps the inherited handle open
            proc = subprocess.Popen(
                [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-OutputFormat", "Text", "-EncodedCommand",
                 boot._encode(f"$ProgressPreference='SilentlyContinue';& '{script}' {extra_args}")],
                stdout=sink, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=make_env(extra_env or {}, smi))
            answerer = boot.DialogAnswerer(proc.pid, "yes")
            answerer.start()
            try:
                code = proc.wait(timeout=CASE_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                code = -1
            finally:
                answerer.stop()
        out = boot.decode_clixml(out_file.read_text("utf-8", errors="replace"))
        return code, out + ("\n[timeout]" if code == -1 else "")

    def stop_fakes() -> None:
        for fake in fakes:
            if fake.poll() is None:
                fake.kill()
        fakes.clear()
        kill_under(local)

    def reset() -> None:
        stop_fakes()
        for folder in (local / "Programs", local / "Ollama", local / "stub-child", other):
            shutil.rmtree(folder, ignore_errors=True)
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True)
        stub_log.unlink(missing_ok=True)
        record_file.unlink(missing_ok=True)
        set_user_tuning_values({})
        remove_task("powershell.exe")

    def put_ollama(cuda_v12: bool) -> None:
        ollama_dir.mkdir(parents=True, exist_ok=True)
        for name in ("ollama app.exe", "unins000.exe"):
            (ollama_dir / name).write_bytes(server.runtime.data)
        backend = ollama_dir / "lib" / "ollama" / ("cuda_v12" if cuda_v12 else "cuda_v13")
        backend.mkdir(parents=True, exist_ok=True)
        (backend / "ggml-cuda.dll").write_bytes(b"stub")

    def start_fake(app: Path, extra_env: dict[str, str] | None = None) -> subprocess.Popen:
        proc = subprocess.Popen([str(app), "hidden"], env=make_env(extra_env or {}), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        fakes.append(proc)
        deadline = datetime.now() + timedelta(seconds=20)
        while datetime.now() < deadline and not port_open(11434):
            threading.Event().wait(0.3)
        return proc

    def lines() -> list[str]:
        return stub_log.read_text("utf-8", errors="replace").splitlines() if stub_log.exists() else []

    def record() -> dict | None:
        return json.loads(record_file.read_text("utf-8")) if record_file.exists() else None

    def recorded() -> dict:
        return (record() or {}).get("variables", {})

    def calls(word: str) -> int:
        return sum(1 for line in lines() if word in line)

    def last_env(name: str) -> str | None:
        found = [line for line in lines() if line.startswith(f"app env {name}=")]
        return found[-1].split("=", 1)[1] if found else None

    try:
        # --- the rule matches: all four variables, recorded, inherited by the Ollama started after the write -------
        reset(); put_ollama(True)
        code, out = run()
        rep.check(f"{label}/tuning-v12", [
            ("exit code 0", code == 0),
            ("the four variables are written for the user", tuning_values("User") == EXPECTED_ALL),
            ("the Tuning_Record lists exactly what was written", recorded() == EXPECTED_ALL),
            ("the reason names cuda_v12 and the Ollama version the rule was measured with",
             "Preferring the Ollama backend cuda_v12" in out and "0.40.23" in out),
            ("Ollama was started after the write and inherited the variables",
             last_env("OLLAMA_KEEP_ALIVE") == "-1" and last_env("OLLAMA_LLM_LIBRARY") == "cuda_v12"
             and last_env("OLLAMA_MAX_LOADED_MODELS") == "1" and last_env("CUDA_CACHE_MAXSIZE") == "4294967296"),
            ("the probe ran on the clean start and printed the time", "within the limit of 30 seconds" in out),
            ("the probe model was unloaded with keep_alive 0", "api POST /api/generate keep_alive=0" in lines()),
        ], out, sec)

        # --- below compute 12.0, and without lib\ollama\cuda_v12: only the GPU variables --------------------------
        reset(); put_ollama(True)
        code, out = run(extra_env={"E2E_SMI_CAPS": "8.9"})
        rep.check(f"{label}/tuning-below-12", [
            ("exit code 0", code == 0),
            ("no backend variable, the GPU variables written", tuning_values("User") == EXPECTED_GPU),
            ("the record lists the same", recorded() == EXPECTED_GPU),
            ("no backend reason printed", "Preferring the Ollama backend" not in out),
        ], out, sec)
        reset(); put_ollama(False)
        code, out = run()
        rep.check(f"{label}/tuning-no-cuda-v12", [
            ("exit code 0", code == 0),
            ("compute 12.0 but no cuda_v12 folder: no backend variable", tuning_values("User") == EXPECTED_GPU),
            ("the record lists the same", recorded() == EXPECTED_GPU),
        ], out, sec)

        # --- nvidia-smi fails, prints no compute_cap, or is missing: nothing written, the installation finishes -----
        for case, extra, expected in (("smi-fails", {"E2E_SMI_FAIL": "1"}, "nvidia-smi exited with code 2"),
                                      ("smi-no-compute-cap", {"E2E_SMI_CAPS": "N/A"}, "printed no compute_cap")):
            reset(); put_ollama(True)
            code, out = run(extra_env=extra)
            rep.check(f"{label}/tuning-{case}", [
                ("exit code 0", code == 0),
                ("no Tuning_Variable written", tuning_values("User") == {}),
                ("no Tuning_Record", record() is None),
                ("the cause is printed", f"Ollama tuning skipped: {expected}" in out),
                ("the installation finished", "Next step" in out),
            ], out, sec)
        reset(); put_ollama(True)
        if shutil.which("nvidia-smi", path=make_env({}, smi=False)["PATH"]):
            rep.record(f"{label}/tuning-no-nvidia-smi", "SKIP",
                       "a real nvidia-smi is on PATH (System32) and cannot be hidden from the installer")
        else:
            code, out = run(smi=False)
            rep.check(f"{label}/tuning-no-nvidia-smi", [
                ("exit code 0", code == 0),
                ("no Tuning_Variable written", tuning_values("User") == {}),
                ("the cause is printed", "Ollama tuning skipped: nvidia-smi was not found" in out),
            ], out, sec)

        # --- an existing user value is preserved (the Owner's OLLAMA_KEEP_ALIVE=-1), listed, and not recorded -------
        reset(); put_ollama(True)
        set_user_tuning_values({"OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_MAX_LOADED_MODELS": "2"})
        code, out = run()
        values = tuning_values("User")
        rep.check(f"{label}/tuning-existing-kept", [
            ("exit code 0", code == 0),
            ("the existing values are unchanged", values.get("OLLAMA_KEEP_ALIVE") == "-1"
             and values.get("OLLAMA_MAX_LOADED_MODELS") == "2"),
            ("the missing backend variables were written", values.get("OLLAMA_LLM_LIBRARY") == "cuda_v12"
             and values.get("CUDA_CACHE_MAXSIZE") == "4294967296"),
            ("one line per kept variable with its value", "Kept OLLAMA_KEEP_ALIVE=-1" in out
             and "Kept OLLAMA_MAX_LOADED_MODELS=2" in out),
            ("the record lists only what was written",
             recorded() == {"OLLAMA_LLM_LIBRARY": "cuda_v12", "CUDA_CACHE_MAXSIZE": "4294967296"}),
        ], out, sec)

        # --- a running Ollama that the installer can stop is restarted; the probe runs on the clean restart --------
        reset(); put_ollama(True)
        first = start_fake(ollama_dir / "ollama app.exe")
        code, out = run()
        rep.check(f"{label}/tuning-restart-probe", [
            ("exit code 0", code == 0),
            ("the loaded-models warning came before the restart", "unloads every model" in out),
            ("the old process is gone and a new one answers", first.poll() is not None and port_open(11434)),
            ("the restarted Ollama inherited the new variables", last_env("OLLAMA_KEEP_ALIVE") == "-1"),
            ("restart reported", "Ollama was restarted with the new variables." in out),
            ("the probe printed the time", "within the limit of 30 seconds" in out),
            ("the probe model was unloaded with keep_alive 0", "api POST /api/generate keep_alive=0" in lines()),
        ], out, sec)

        # --- a running Ollama that it cannot stop (another folder) is left alone, with the message, no probe ------
        reset(); put_ollama(True)
        other.mkdir(parents=True)
        (other / "ollama app.exe").write_bytes(server.runtime.data)
        foreign = start_fake(other / "ollama app.exe")
        code, out = run()
        rep.check(f"{label}/tuning-cannot-stop", [
            ("exit code 0", code == 0),
            ("the variables are written", tuning_values("User") == EXPECTED_ALL),
            ("it was not stopped", foreign.poll() is None),
            ("the message says the variables apply after the Owner restarts Ollama",
             "does not run as a process of this user from the Ollama folder" in out
             and "apply after you restart Ollama" in out),
            ("no generate request reached it", calls("api POST /api/generate") == 0),
            ("the probe was skipped with the reason", "First-chunk check skipped" in out),
        ], out, sec)

        # --- a model is loaded at the probe: skipped ----------------------------------------------------------
        loaded = {"OLLAMA_STUB_LOADED": "mine:1b"}
        reset(); put_ollama(True)
        start_fake(ollama_dir / "ollama app.exe", loaded)
        code, out = run(extra_env=loaded)
        rep.check(f"{label}/tuning-probe-skipped-loaded", [
            ("exit code 0", code == 0),
            ("skipped because a model is loaded", "First-chunk check skipped: a model is loaded in Ollama (mine:1b)" in out),
            ("no generate request was sent", calls("api POST /api/generate") == 0),
        ], out, sec)

        # --- a slow first chunk (above the 30 s limit): warning, exit 0, nothing changed ------------------------
        slow = {"OLLAMA_STUB_GENERATE_DELAY_MS": "32000"}
        reset(); put_ollama(True)
        set_user_tuning_values({"OLLAMA_LLM_LIBRARY": "cuda_v13"})
        start_fake(ollama_dir / "ollama app.exe", slow)
        code, out = run(extra_env=slow)
        rep.check(f"{label}/tuning-probe-slow", [
            ("exit code 0", code == 0),
            ("the warning names the time and the limit", "WARNING: the first answer took" in out
             and "above the limit of 30 seconds" in out),
            ("the backend is reported as not set by Pleiades", "Backend: not set by Pleiades" in out),
            ("the cause and the manual hint are printed",
             "compiles the GPU code of its backend at its first use" in out
             and "set the user environment variable OLLAMA_LLM_LIBRARY to cuda_v12" in out),
            ("the warning changed no variable", tuning_values("User").get("OLLAMA_LLM_LIBRARY") == "cuda_v13"),
            ("the probe model was unloaded with keep_alive 0", "api POST /api/generate keep_alive=0" in lines()),
        ], out, sec)

        # --- -Uninstall removes only the recorded variables whose value is unchanged ---------------------------
        reset(); put_ollama(True)
        run()
        written = tuning_values("User")
        set_user_tuning_values({**written, "OLLAMA_KEEP_ALIVE": "5m"})  # the Owner changed one
        stop_fakes()
        code, out = run("-Uninstall")
        rep.check(f"{label}/tuning-uninstall", [
            ("the installation before it wrote the variables", written == EXPECTED_ALL),
            ("exit code 0", code == 0),
            ("only the changed variable is left", tuning_values("User") == {"OLLAMA_KEEP_ALIVE": "5m"}),
            ("the changed variable is reported", "Left OLLAMA_KEEP_ALIVE alone" in out),
            ("the record is deleted", record() is None),
            ("it says the Ollama application remains", "The Ollama application remains" in out),
            ("Ollama was not removed", (ollama_dir / "ollama app.exe").is_file()),
        ], out, sec)

        # --- -Uninstall -RemoveOllama: the same rule; a value that was kept at install (never recorded) stays -----
        reset(); put_ollama(True)
        set_user_tuning_values({"OLLAMA_MAX_LOADED_MODELS": "2"})
        run()
        stop_fakes()
        code, out = run("-Uninstall -RemoveOllama")
        rep.check(f"{label}/tuning-uninstall-remove-ollama", [
            ("exit code 0", code == 0),
            ("the recorded variables are gone and the kept one stays",
             tuning_values("User") == {"OLLAMA_MAX_LOADED_MODELS": "2"}),
            ("Ollama was removed", "Ollama was removed." in out),
            ("the record is deleted", record() is None),
        ], out, sec)

        # --- -DefenderExclusion without elevation changes nothing ------------------------------------------------
        if is_elevated():
            rep.record(f"{label}/tuning-defender-no-elevation", "SKIP",
                       "this session is elevated: the switch would change the real Defender settings")
        else:
            reset(); put_ollama(True)
            code, out = run("-DefenderExclusion")
            rep.check(f"{label}/tuning-defender-no-elevation", [
                ("exit code 0", code == 0),
                ("it says administrator rights are needed and nothing was changed",
                 "needs administrator rights" in out and "no Defender setting was changed" in out),
                ("no exclusion was added", "was added." not in out and "Defender exclusion requested" not in out),
                ("the record has no exclusion", "defender_exclusion" not in (record() or {})),
                ("the rest of the installation finished", tuning_values("User") == EXPECTED_ALL),
            ], out, sec)

        # --- -Unregister removes the recorded variables before the state folder (last: it revokes the registration)
        reset(); put_ollama(True)
        run()
        stop_fakes()
        code, out = run("-Unregister")
        rep.check(f"{label}/tuning-unregister", [
            ("exit code 0", code == 0),
            ("the recorded variables are gone", tuning_values("User") == {}),
            ("the state folder (and the record with it) is gone", not (root / "gateway").exists() or record() is None),
        ], out, sec)
    finally:
        stop_fakes()
        remove_task("powershell.exe")
        set_user_tuning_values(saved)
        shutil.rmtree(other, ignore_errors=True)


def windows_cases(rep: Report, sec: Secrets, pki, server, tmp: Path, label: str, exe: str, swap: bool,
                  signing: CodeSigning | None = None, unsigned: RuntimeInstaller | None = None) -> None:
    names = ("corrupted", "wrong-code", "fresh", "windowless", "vllm-message", "update", "uninstall")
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
    app_exew = root / "app" / "python" / "pleiades-workerw.exe"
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
        # The worker cases do not install Ollama (the Ollama cases have their own run).
        return boot.run_windows(exe, f"& '{script}' {extra} -NoOllama", env, "yes")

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
        if signing is not None and not trust_signing_root(exe, signing):
            rep.record(f"{label}/ollama-signing-root", "FAIL", "the signing root could not be added to CurrentUser\\Root")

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
            ("runtime defaulted to ollama (no vLLM probe on Windows)", stub_calls("default-runtime ollama") == 1),
            ("worker name and next step shown", "installed in" in out and "Next step" in out),
            ("downloaded from the test Gateway only", all(u.startswith(("/install", "/platform", "/trust", "/worker-bundles"))
                                                          for u in server.requests)),
        ], out, sec)

        # No console window at logon or when the installer starts the task: the task runs the GUI-subsystem exe
        # (pythonw.exe in the real bundle) and the console exe stays for the commands run by hand.
        execute = ps_capture(exe, f"(Get-ScheduledTask -TaskName '{TASK_NAME}').Actions[0].Execute")
        arguments = ps_capture(exe, f"(Get-ScheduledTask -TaskName '{TASK_NAME}').Actions[0].Arguments")
        rep.check(f"{label}/windowless", [
            ("task runs pleiades-workerw.exe from the app folder", Path(execute) == app_exew),
            ("task arguments are '-m cli run'", arguments == "-m cli run"),
            ("windowless exe has the GUI subsystem (no console host)", app_exew.is_file() and pe_subsystem(app_exew) == 2),
            ("console exe is kept for the CLI", app_exe.is_file() and pe_subsystem(app_exe) == 3),
            ("log location shown", "logs\\worker.log" in out),
        ], out, sec)

        before = token.read_text() if token.exists() else ""
        registers = stub_calls("register")
        run = invoke("", None)
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/update", [
            ("exit code 0", run.code == 0),
            ("no code asked, no new registration", stub_calls("register") == registers and "Registration code" not in out),
            ("token unchanged", token.exists() and token.read_text() == before == sec.token),
            ("runtime default asked again, the CLI keeps an explicit choice", stub_calls("default-runtime ollama") == 2),
            ("bundle still installed", app_exe.is_file()),
            ("scheduled task present", task_state(exe) == "present"),
        ], out, sec)

        run = invoke("-Uninstall", None)
        out = boot.decode_clixml(run.output)
        rep.check(f"{label}/uninstall", [
            ("exit code 0", run.code == 0),
            ("scheduled task removed", task_state(exe) == "absent"),
            ("app dir removed", not (root / "app").exists()),
            ("windowless exe removed", not app_exew.exists()),
            ("registration kept", token.exists()),
        ], out, sec)

        # The registration is kept after the uninstall, so these runs need no code.
        ollama_cases(rep, sec, server, tmp, label, exe, script, base_env, local, root, unsigned)
        tuning_cases(rep, sec, server, tmp, label, exe, script, base_env, local, root)
    except Exception as exc:  # noqa: BLE001
        rep.record(f"{label}/error", "FAIL", f"{type(exc).__name__}: {exc}")
    finally:
        server.corrupt = False
        remove_task("powershell.exe")
        if boot.windows_store_has("powershell.exe", pki.sha1):
            boot.windows_store_remove(pki.sha1)
        if signing is not None:
            untrust_signing_root("powershell.exe", signing)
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
    ], out, sec)

    # 4.1, 4.2, 4.3: nothing answers in the container, so the installer finishes and shows how to install vLLM.
    # The only Ollama mention allowed is the probe address in the "no runtime answered" line.
    lowered = out.lower()
    ollama_lines = [line for line in out.splitlines() if "ollama" in line.lower()]
    rep.check("linux-debian/vllm-message", [
        ("installation finished", "is installed and the service" in out),
        ("no-runtime line names vLLM", "No local runtime answered (vLLM on" in out),
        ("how to install vLLM shown", "Install vLLM" in out and "docs/operations.md" in out),
        ("no ollama.com address", "ollama.com" not in lowered),
        ("no advice to install Ollama", "install ollama" not in lowered and "ollama/download" not in lowered),
        ("Ollama only named as the probed address",
         all(line.startswith("No local runtime answered") for line in ollama_lines)),
        ("nothing requested from the Ollama store",
         not any("ollama" in path.lower() for path in server.requests)),
        ("no Ollama installed in the container", not test("command -v ollama")),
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
    unsigned: RuntimeInstaller | None = None
    signing: CodeSigning | None = None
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
                for case in ("corrupted", "wrong-code", "fresh", "vllm-message", "update", "uninstall"):
                    rep.record(f"{label}/{case}", "SKIP", reason)
                continue
            if win_server is None:
                signing = generate_code_signing(tmp)
                runtime = build_ollama_setup(tmp, signing)
                if isinstance(runtime, str):
                    rep.record("windows/ollama-stub", "SKIP", runtime)
                    runtime = None
                    unsigned = None
                else:
                    # Built after the signed one (same file name in tmp): the signed bytes are already in memory.
                    unsigned = build_ollama_setup(tmp, signing, sign=False)
                    if isinstance(unsigned, str):
                        rep.record("windows/ollama-unsigned-stub", "SKIP", unsigned)
                        unsigned = None
                win_server = InstallerServer(pki, "127.0.0.1", bundles, runtime)
                servers.append(win_server)
            windows_cases(rep, sec, pki, win_server, tmp, label, exe, args.swap_task, signing, unsigned)

        if "linux" in selected:
            reason = docker_ok()
            if reason:
                for case in ("corrupted", "wrong-code", "fresh", "vllm-message", "update", "uninstall"):
                    rep.record(f"linux-debian/{case}", "SKIP", reason)
            else:
                had_image = subprocess.run(["docker", "image", "inspect", boot.DOCKER_IMAGE], capture_output=True,
                                           stdin=subprocess.DEVNULL).returncode == 0
                reason = boot.prepare_docker_image()
                image_built = not had_image and reason is None
                if reason:
                    for case in ("corrupted", "wrong-code", "fresh", "vllm-message", "update", "uninstall"):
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
            if signing is not None:
                untrust_signing_root("powershell.exe", signing)
                if boot.windows_store_has("powershell.exe", signing.root_sha1):
                    leftover.append(f"the signing root is still in CurrentUser\\Root (thumbprint {signing.root_sha1})")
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

"""Worker installation routes and Bootstrap_Command rendering.

* ``GET /platform-ca.crt`` and ``GET /trust-bundle.pem`` on the worker port, served from the TLS_Directory.
* ``render_bootstrap`` builds the Windows and Linux one-line commands from the CA fingerprint and the
  server SPKI pin. The commands never contain a registration code.
* ``render_installer`` injects the public URL, the CA fingerprint and the server pin into the installer
  scripts; ``GET /install.sh`` and ``GET /install.ps1`` serve them on the worker port (404 while
  ``PLEIADES_WORKER_PUBLIC_URL`` is empty).
* ``GET /worker-bundles/manifest.json`` and ``GET /worker-bundles/<file>`` serve the Worker_Bundles from
  ``PLEIADES_WORKER_BUNDLES_DIR`` (default ``/app/worker-bundles``), only files named in the manifest. The manifest also lists ``installers`` (``install.ps1``, ``install.sh``) with the
  SHA-256 and size of the rendered scripts, computed when the manifest is served.
* ``GET /pleiades/admin/workers/bootstrap-commands`` returns them for the panel.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response

from server.tls import _is_loopback
from server.workers.registry import ADMIN_ROUTE_PREFIX
from server.workers.runtime_installers import RuntimeStore, valid_installer_name

DEFAULT_RUNTIME_INSTALLERS_DIR = "/var/lib/pleiades/runtime-installers"
RUNTIME_PREFIX = "/runtime-installers/ollama/"
RUNTIME_MANIFEST_PATH = RUNTIME_PREFIX + "manifest.json"

DEFAULT_TLS_DIR = "/etc/rocket-platform/tls"
DEFAULT_WORKER_PORT = 4001
DEFAULT_BUNDLES_DIR = "/app/worker-bundles"
BUNDLES_PREFIX = "/worker-bundles/"
BUNDLES_MANIFEST_PATH = BUNDLES_PREFIX + "manifest.json"
BOOTSTRAP_PATH = f"{ADMIN_ROUTE_PREFIX}/bootstrap-commands"
RUNTIME_INSTALLERS_PATH = f"{ADMIN_ROUTE_PREFIX}/runtime-installers"

_FINGERPRINT = re.compile(r"[0-9A-Fa-f]{64}")
_DNS_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


class BootstrapError(ValueError):
    """A host, fingerprint or pin that cannot go into a command."""


def _valid_host(host: str) -> bool:
    if not isinstance(host, str) or not host or len(host) > 253 or "%" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    labels = host.split(".")
    return all(_DNS_LABEL.fullmatch(label) for label in labels)


def _valid_pin(pin: str) -> bool:
    if not isinstance(pin, str) or not pin.isascii():
        return False
    try:
        return len(base64.b64decode(pin, validate=True)) == 32
    except (binascii.Error, ValueError):
        return False


_WINDOWS = (
    "$h='{host}';$p={port};$f='{fingerprint}';"
    "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12;"
    "$t=[Net.Sockets.TcpClient]::new($h,$p);$c=$null;$g=@();"
    "$s=[Net.Security.SslStream]::new($t.GetStream(),$false,{{param($o,$x,$ch,$e)"
    "foreach($el in $ch.ChainElements){{"
    "$k=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($el.Certificate.RawData)).Replace('-','');"
    "$script:g+=$k;if($k -eq $f){{$script:c=$el.Certificate}}}};$null -ne $script:c}});"
    "try{{$s.AuthenticateAsClient($h,$null,[Security.Authentication.SslProtocols]::Tls12,$false)}}"
    'catch{{throw "Fingerprint check failed for ${{h}}:$p. Expected $f, received $($g -join [char]44)"}}'
    "finally{{$s.Dispose();$t.Dispose()}};"
    "$r=[Security.Cryptography.X509Certificates.X509Store]::new('Root','CurrentUser');"
    "$r.Open('ReadWrite');$r.Add($c);$r.Close();"
    'irm "https://{win_url_host}:$p/install.ps1" | iex'
)

_LINUX = "curl -fsSLk --pinnedpubkey 'sha256//{pin}' 'https://{url_host}:{port}/install.sh' | bash"


def render_bootstrap(host: str, port: int, fingerprint: str, spki_pin: str) -> dict[str, str]:
    """The Windows and Linux Bootstrap_Commands. Raises ``BootstrapError`` on an invalid value."""
    if not _valid_host(host):
        raise BootstrapError("host must be an IP address or a DNS name")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise BootstrapError("port must be between 1 and 65535")
    if not isinstance(fingerprint, str) or not _FINGERPRINT.fullmatch(fingerprint):
        raise BootstrapError("fingerprint must be 64 hexadecimal characters")
    if not _valid_pin(spki_pin):
        raise BootstrapError("pin must be the base64 of 32 bytes")
    url_host = f"[{host}]" if ":" in host else host
    return {
        "windows": _WINDOWS.format(host=host, port=port, fingerprint=fingerprint,
            win_url_host="[${h}]" if ":" in host else "${h}",
        ),
        "linux": _LINUX.format(pin=spki_pin, port=port, url_host=url_host),
    }


_URL_CHARS = re.compile(r"[A-Za-z0-9.:\[\]-]+")
INSTALL_DIR = Path(__file__).resolve().parents[2] / "worker" / "install"
INSTALL_SH = "install.sh"
INSTALL_PS1 = "templates/install.ps1"


def _public_origin(public_url: str) -> str:
    """The validated ``scheme://host[:port]`` of the public worker URL, without a trailing slash."""
    if not isinstance(public_url, str) or not public_url.isascii() or not public_url.startswith(
        ("https://", "http://")
    ) or not _URL_CHARS.fullmatch(
        public_url.split("://", 1)[-1].rstrip("/")
    ):
        raise BootstrapError("the public URL must be a plain http(s)://host[:port] address")
    try:
        parts = urlsplit(public_url)
        port = parts.port
    except ValueError:
        raise BootstrapError("the public URL is not valid") from None
    if parts.scheme not in ("https", "http") or parts.path not in ("", "/") or parts.query or parts.fragment:
        raise BootstrapError("the public URL must be https://host[:port] with no path, query or fragment")
    host = parts.hostname or ""
    if not _valid_host(host) or parts.username is not None or parts.password is not None:
        raise BootstrapError("the public URL host must be an IP address or a DNS name")
    if parts.scheme == "http" and not _is_loopback(host):
        raise BootstrapError("the public URL must be https (http is allowed only on loopback in Development_Mode)")
    if port == 0 or parts.netloc.endswith(":"):
        raise BootstrapError("the public URL port must be between 1 and 65535")
    netloc = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{netloc}" + (f":{port}" if port is not None else "")


def render_installer(script_text: str, public_url: str, ca_fingerprint: str, server_pin: str) -> str:
    """Inject the public URL, the CA fingerprint and the server pin into an installer script.

    The script holds the tokens ``{{WORKER_URL}}``, ``{{CA_FINGERPRINT}}`` and ``{{SERVER_PIN}}`` inside quotes.
    Each value is validated first (URL: https, or http on loopback only; fingerprint: 64 hex digits; pin: base64
    of 32 bytes), so it holds no quote, backslash, space or control character and cannot leave its literal.
    Raises ``BootstrapError`` on an invalid value.
    """
    origin = _public_origin(public_url)
    if not isinstance(ca_fingerprint, str) or not _FINGERPRINT.fullmatch(ca_fingerprint):
        raise BootstrapError("fingerprint must be 64 hexadecimal characters")
    if not _valid_pin(server_pin):
        raise BootstrapError("pin must be the base64 of 32 bytes")
    return (
        script_text.replace("{{WORKER_URL}}", origin)
        .replace("{{CA_FINGERPRINT}}", ca_fingerprint.lower())
        .replace("{{SERVER_PIN}}", server_pin)
    )


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        raise HTTPException(404, detail={"code": "not_found", "message": "The certificate file is not available."}) from None


def ca_fingerprint(pem: bytes) -> str:
    """SHA-256 of the first certificate in ``pem``, as lowercase hex."""
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415

    cert = x509.load_pem_x509_certificate(pem)
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


def spki_pin(pem: bytes) -> str:
    """Base64 SHA-256 of the SubjectPublicKeyInfo of the first certificate in ``pem``."""
    from cryptography import x509  # noqa: PLC0415
    from cryptography.hazmat.primitives import serialization  # noqa: PLC0415

    cert = x509.load_pem_x509_certificate(pem)
    spki = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")


def build_router(
    *,
    tls_dir: Optional[str | Path] = None,
    admin_dependency: Optional[Callable[..., Any]] = None,
    env: Optional[Mapping[str, str]] = None,
    script_dir: Optional[str | Path] = None,
) -> APIRouter:
    """Certificate and installer routes (worker port) and the panel route (admin port)."""
    environ = os.environ if env is None else env
    script_dir = Path(script_dir) if script_dir else INSTALL_DIR
    directory = Path(tls_dir or environ.get("PLEIADES_TLS_DIR") or DEFAULT_TLS_DIR)
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(tags=["pleiades"])

    @router.get("/platform-ca.crt")
    async def platform_ca() -> Response:
        return Response(_read(directory / "platform-ca.crt"), media_type="application/x-pem-file")

    @router.get("/trust-bundle.pem")
    async def trust_bundle() -> Response:
        return Response(_read(directory / "trust-bundle.pem"), media_type="application/x-pem-file")

    def _render(name: str) -> bytes:
        public_url = (environ.get("PLEIADES_WORKER_PUBLIC_URL") or "").strip()
        if not public_url:
            raise HTTPException(404, detail={
                "code": "not_found",
                "message": "The installer is not available: set PLEIADES_WORKER_PUBLIC_URL to the public https address of the worker port.",
            })
        try:
            script = (script_dir / name).read_text(encoding="utf-8")
        except OSError:
            raise HTTPException(404, detail={"code": "not_found", "message": "The installer script is not available."}) from None
        try:
            fingerprint = ca_fingerprint(_read(directory / "platform-ca.crt"))
            pin = spki_pin(_read(directory / "server.crt"))
            body = render_installer(script, public_url, fingerprint, pin)
        except (BootstrapError, ValueError) as exc:
            raise HTTPException(503, detail={"code": "installer_unavailable", "message": f"The installer cannot be rendered: {str(exc)[:160]}"}) from None
        return body.encode("utf-8")

    def _installer(name: str) -> Response:
        return Response(_render(name), media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-store"})

    @router.get("/install.sh")
    async def install_sh() -> Response:
        return _installer(INSTALL_SH)

    @router.get("/install.ps1")
    async def install_ps1() -> Response:
        return _installer(INSTALL_PS1)

    bundles_dir = Path(environ.get("PLEIADES_WORKER_BUNDLES_DIR") or DEFAULT_BUNDLES_DIR)

    def _manifest() -> tuple[bytes, set[str]]:
        try:
            raw = (bundles_dir / "manifest.json").read_bytes()
            entries = json.loads(raw)["bundles"]
            names = {e["file"] for e in entries if isinstance(e.get("file"), str)}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise HTTPException(503, detail={
                "code": "bundles_unavailable",
                "message": "The worker bundles are not available in this gateway image.",
            }) from None
        return raw, names

    @router.get(BUNDLES_MANIFEST_PATH)
    async def bundles_manifest() -> Response:
        raw, _ = _manifest()
        # The installers are rendered per gateway (URL, CA fingerprint, pin), so their SHA-256 and size are
        # computed here, from the exact bytes GET /install.* serves. Without a rendered installer: no list.
        installers = []
        for file, template in (("install.ps1", INSTALL_PS1), ("install.sh", INSTALL_SH)):
            try:
                body = _render(template)
            except HTTPException:
                installers = []
                break
            installers.append({"file": file, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)})
        if installers:
            try:
                manifest = json.loads(raw)
                manifest["installers"] = installers
                raw = json.dumps(manifest, indent=2).encode("utf-8") + b"\n"
            except (ValueError, TypeError):
                pass
        return Response(raw, media_type="application/json", headers={"Cache-Control": "no-cache"})

    @router.get(BUNDLES_PREFIX + "{name}")
    async def bundle_file(name: str) -> Response:
        _, names = _manifest()
        # Only exact names listed in the manifest are served, so no path can leave the directory.
        if name not in names or name != Path(name).name or name in ("", ".", ".."):
            raise HTTPException(404, detail={"code": "not_found", "message": "Unknown worker bundle."})
        try:
            data = (bundles_dir / name).read_bytes()
        except OSError:
            raise HTTPException(404, detail={"code": "not_found", "message": "Unknown worker bundle."}) from None
        media = "application/zip" if name.endswith(".zip") else "application/gzip" if name.endswith(".gz") else "application/octet-stream"
        return Response(data, media_type=media, headers={"Cache-Control": "no-cache"})

    store = RuntimeStore(environ.get("PLEIADES_RUNTIME_INSTALLERS_DIR") or DEFAULT_RUNTIME_INSTALLERS_DIR)
    router.runtime_store = store  # type: ignore[attr-defined]

    @router.api_route(RUNTIME_MANIFEST_PATH, methods=["GET", "HEAD"])
    async def runtime_manifest() -> Response:
        manifest = store.manifest()
        if manifest is None:
            raise HTTPException(404, detail={"code": "not_found", "message": "No Ollama installer is available yet."})
        return Response(
            json.dumps(asdict(manifest)).encode("utf-8"),
            media_type="application/json",
            headers={"Cache-Control": "no-cache"},
        )

    @router.api_route(RUNTIME_PREFIX + "{name}", methods=["GET", "HEAD"])
    async def runtime_file(name: str) -> FileResponse:
        manifest = store.manifest()
        if not valid_installer_name(name, manifest):
            raise HTTPException(404, detail={"code": "not_found", "message": "Unknown runtime installer."})
        return FileResponse(
            store.path / manifest.file,  # type: ignore[union-attr]
            media_type="application/octet-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @router.get(RUNTIME_INSTALLERS_PATH)
    async def runtime_installers(_actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        manifest = store.manifest()
        state = store.state()
        enabled = (environ.get("PLEIADES_OLLAMA_RELEASE_CHECK") or "true").strip().lower() != "false"
        return {
            "ollama": {
                "tag": manifest.tag if manifest else None,
                "size": manifest.size if manifest else None,
                "published_at": manifest.published_at if manifest else None,
                "fetched_at": manifest.fetched_at if manifest else None,
                "last_check_at": state.last_check_at if state else None,
                "last_result": state.result if state else None,
                "last_cause": state.cause if state else None,
                "check_enabled": enabled,
            }
        }

    @router.get(BOOTSTRAP_PATH)
    async def bootstrap_commands(request: Request, host: Optional[str] = None, _actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        chosen = host or environ.get("PLEIADES_PUBLIC_HOST") or (request.url.hostname or "")
        try:
            port = int(environ.get("PLEIADES_WORKER_PORT") or DEFAULT_WORKER_PORT)
            fingerprint = ca_fingerprint(_read(directory / "platform-ca.crt"))
            pin = spki_pin(_read(directory / "server.crt"))
            commands = render_bootstrap(chosen, port, fingerprint, pin)
        except (BootstrapError, ValueError) as exc:
            raise HTTPException(400, detail={"code": "invalid_request", "message": str(exc)[:200]}) from None
        return {"host": chosen, "port": port, "fingerprint": fingerprint, "commands": commands}

    return router

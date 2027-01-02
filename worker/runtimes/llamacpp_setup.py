"""Install the pinned llama.cpp build on this machine: the real download, the start check and the entry point.

``llamacpp_install.install`` does the verified, side-by-side install and takes the network and the start
check as arguments. This module supplies the real ones:

* ``https_fetch`` downloads a pinned release asset over verified HTTPS, streams it to disk and stops at a size
  limit. Every redirect must stay on HTTPS. The SHA-256 of the pin is checked afterwards by ``install``.
* ``run_start_check`` runs ``llama-server --version`` with a timeout.
* ``install_llamacpp`` picks the asset key from the operating system and the NVIDIA driver and calls ``install``.
  It refuses, before any download, when no NVIDIA driver can be read or the driver is too old for both builds.

Everything that touches the machine (``nvidia-smi``, the network, the process) is injectable, so tests never
download or run anything.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urljoin, urlsplit

import httpx

from .llamacpp_args import select_cuda_build
from .llamacpp_install import (
    OFFICIAL,
    Fetch,
    InstallError,
    Pin,
    StartCheck,
    VariantUnsupportedError,
    asset_key,
    install,
    load_pin,
    load_variant_pin,
    variant_root,
)

MAX_ASSET_BYTES = 2 * 1024**3  # the largest pinned archive is well under this
MAX_REDIRECTS = 5
START_CHECK_TIMEOUT_SECONDS = 30.0
NVIDIA_SMI_TIMEOUT_SECONDS = 15.0
_EXECUTABLES = ("llama-server.exe", "llama-server")
_X64 = frozenset({"amd64", "x86_64", "x64"})

Run = Callable[..., "subprocess.CompletedProcess[str]"]


class SetupRefused(InstallError):
    """The machine cannot take the pinned build (no NVIDIA driver, driver too old, unsupported system)."""

    code = "llamacpp_setup_refused"


class DownloadError(InstallError):
    """The asset could not be downloaded within the limits."""

    code = "llamacpp_download_failed"


def os_name(platform_name: Optional[str] = None, machine: Optional[str] = None) -> str:
    """``windows`` or ``linux`` for a 64-bit x86 machine; raises ``SetupRefused`` for anything else."""
    name = platform_name if platform_name is not None else sys.platform
    arch = (machine if machine is not None else platform.machine()).lower()
    if arch not in _X64:
        raise SetupRefused(f"no pinned llama.cpp build for the architecture {arch or 'unknown'}")
    if name.startswith("win"):
        return "windows"
    if name.startswith("linux"):
        return "linux"
    raise SetupRefused(f"no pinned llama.cpp build for the system {name}")


def read_nvidia_driver(run: Optional[Run] = None, which: Optional[Callable[[str], Optional[str]]] = None) -> Optional[str]:
    """The driver version of the first NVIDIA GPU, or ``None`` when ``nvidia-smi`` is missing or says nothing."""
    exe = (which or shutil.which)("nvidia-smi")
    if not exe:
        return None
    try:
        out = (run or subprocess.run)(
            [exe, "--query-gpu=driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=NVIDIA_SMI_TIMEOUT_SECONDS, check=False, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    for line in (out.stdout or "").splitlines():
        value = line.strip()
        if value:
            return value
    return None


def _require_https(url: str) -> None:
    if urlsplit(url).scheme != "https":
        raise DownloadError("only https:// addresses are downloaded")


def https_fetch(
    url: str,
    dest: Path,
    *,
    max_bytes: int = MAX_ASSET_BYTES,
    client: Optional[httpx.Client] = None,
    progress: Optional[Callable[[int, Optional[int]], None]] = None,
) -> None:
    """Download ``url`` to ``dest`` (streamed, TLS verified, HTTPS-only redirects, size limit).

    The file is written as ``dest.part`` and moved to ``dest`` only when complete, so a failed or cut download
    never leaves a file that looks finished. The caller verifies the SHA-256.
    """
    _require_https(url)
    own = client is None
    http = client or httpx.Client(verify=True, timeout=httpx.Timeout(60.0, connect=15.0))
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            with http.stream("GET", current, follow_redirects=False) as res:
                if res.is_redirect:
                    location = res.headers.get("location")
                    if not location:
                        raise DownloadError("redirect without a location")
                    current = urljoin(current, location)
                    _require_https(current)
                    continue
                if res.status_code != 200:
                    raise DownloadError(f"download failed with HTTP {res.status_code}")
                declared = res.headers.get("content-length")
                total = int(declared) if declared and declared.isdigit() else None
                if total is not None and total > max_bytes:
                    raise DownloadError("the asset is larger than the size limit")
                received = 0
                with part.open("wb") as handle:
                    for block in res.iter_bytes(1 << 20):
                        received += len(block)
                        if received > max_bytes:
                            raise DownloadError("the asset is larger than the size limit")
                        handle.write(block)
                        if progress is not None:
                            progress(received, total)
                if total is not None and received != total:
                    raise DownloadError("the download was cut short")
                os.replace(part, dest)
                return
        raise DownloadError("too many redirects")
    except httpx.HTTPError as exc:
        raise DownloadError(f"download failed ({type(exc).__name__})") from exc
    finally:
        part.unlink(missing_ok=True)
        if own:
            http.close()


def find_server(directory: Path) -> Optional[Path]:
    for name in _EXECUTABLES:
        for found in directory.rglob(name):
            if found.is_file():
                return found
    return None


def run_start_check(directory: Path, run: Optional[Run] = None, timeout: float = START_CHECK_TIMEOUT_SECONDS) -> bool:
    """Run ``llama-server --version`` from the extracted build. True when it exits with 0 in time."""
    exe = find_server(directory)
    if exe is None:
        return False
    env = dict(os.environ)
    lib_var = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
    env[lib_var] = str(exe.parent) + os.pathsep + env.get(lib_var, "")
    if os.name != "nt":
        exe.chmod(exe.stat().st_mode | 0o111)
    try:
        result = (run or subprocess.run)(
            [str(exe), "--version"], capture_output=True, text=True, timeout=timeout, check=False,
            stdin=subprocess.DEVNULL, env=env, cwd=str(exe.parent),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def select_asset_key(driver: Optional[str], system: str) -> str:
    """The pin key for this system and driver, e.g. ``windows-cuda12``. Raises ``SetupRefused``."""
    if not driver:
        raise SetupRefused("no readable NVIDIA driver: llama.cpp is installed only for an NVIDIA GPU")
    build = select_cuda_build(driver)
    if build is None:
        raise SetupRefused(f"the NVIDIA driver {driver} is too old for the pinned CUDA builds")
    return asset_key(system, build)


def install_llamacpp(
    root: Path,
    *,
    fetch: Optional[Fetch] = None,
    start_check: Optional[StartCheck] = None,
    driver: Optional[str] = None,
    read_driver: Optional[Callable[[], Optional[str]]] = None,
    system: Optional[str] = None,
    pin: Optional[Pin] = None,
    variant: Optional[str] = None,
    pin_path: Optional[Path] = None,
) -> Path:
    """Install the pinned build for this machine under ``root`` and return the version directory.

    ``variant`` names a build of the pin file: it is installed side by side under ``<root>/builds/<variant>/`` with its
    own ``current`` pointer, and the official build is not touched. An unknown name raises ``UnknownVariantError`` and a
    build without an asset for this system raises ``VariantUnsupportedError``, both before any download.

    Refuses (``SetupRefused``) before any download when the system is not supported or no NVIDIA driver can be
    read. Any other failure raises an ``InstallError`` and leaves the current version as it was.
    """
    chosen_system = system or os_name()
    found = driver if driver is not None else (read_driver or read_nvidia_driver)()
    if variant and variant != OFFICIAL:
        chosen = pin or load_variant_pin(variant, pin_path)
        key = select_asset_key(found, chosen_system)
        if not chosen.assets.get(key):
            raise VariantUnsupportedError(f"the build {variant} has no asset for {key}")
        return install(chosen, key, variant_root(root, variant), fetch or https_fetch, start_check or run_start_check)
    key = select_asset_key(found, chosen_system)
    return install(pin or (load_pin(pin_path) if pin_path else load_pin()), key, root, fetch or https_fetch, start_check or run_start_check)

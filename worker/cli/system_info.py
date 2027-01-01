"""Hardware report for ``hello`` and ``heartbeat`` (the shape ``clean_hardware`` in the server accepts)."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

import psutil

from .procflags import NO_WINDOW


def _gpus() -> list[dict[str, Any]]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    gpus = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3:
            continue
        try:
            gpus.append({"name": parts[0], "vram_total_gb": round(float(parts[1]) / 1024, 2), "vram_free_gb": round(float(parts[2]) / 1024, 2)})
        except ValueError:
            continue
    return gpus


def gpu_memory_gb() -> Optional[tuple[float, float]]:
    """``(used, free)`` GPU memory in GB summed over all GPUs, or ``None`` when there is no NVIDIA GPU."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.used,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    used = free = 0.0
    found = False
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        try:
            used += float(parts[0]) / 1024
            free += float(parts[1]) / 1024
            found = True
        except (ValueError, IndexError):
            continue
    return (used, free) if found else None


def gpu_utilization() -> Optional[tuple[float, ...]]:
    """``utilization.gpu`` (percent) of each NVIDIA GPU, or ``None`` when it cannot be read."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    values: list[float] = []
    for line in out.splitlines():
        try:
            values.append(float(line.strip()))
        except ValueError:
            return None
    return tuple(values) if values else None


def gpu_temperature_c() -> Optional[float]:
    """Highest ``temperature.gpu`` (Celsius) over the NVIDIA GPUs, or ``None`` when it cannot be read."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    values: list[float] = []
    for line in out.splitlines():
        try:
            value = float(line.strip())
        except ValueError:
            continue  # "[N/A]" on a GPU that reports no temperature
        if value == value and 0 <= value <= 200:
            values.append(value)
    return max(values) if values else None


def ollama_models_dir() -> Path:
    """The folder Ollama keeps its models in: ``OLLAMA_MODELS``, else the per-user default, else the Linux service one."""
    configured = os.environ.get("OLLAMA_MODELS", "").strip()
    if configured:
        return Path(configured).expanduser()
    per_user = Path.home() / ".ollama" / "models"
    service = Path("/usr/share/ollama/.ollama/models")
    if not per_user.exists() and service.exists():
        return service
    return per_user


def disk_free_bytes(folder: Optional[Path] = None) -> Optional[int]:
    """Free bytes of the volume that holds the Ollama models (Disk_Free), or ``None`` when it cannot be read.

    The folder may not exist yet, so the nearest existing parent decides which volume is measured.
    """
    path = folder if folder is not None else ollama_models_dir()
    try:
        path = path.absolute()
        while not path.exists() and path != path.parent:
            path = path.parent
        return int(shutil.disk_usage(path).free)
    except (OSError, ValueError):
        return None


def collect_hardware() -> dict[str, Any]:
    hardware: dict[str, Any] = {
        "gpus": _gpus(),
        "cpu_threads": psutil.cpu_count(logical=True) or 1,
        "ram_total_gb": round(psutil.virtual_memory().total / 1024**3, 1),
    }
    free = disk_free_bytes()
    if free is not None:
        hardware["disk_free_bytes"] = free  # the Gateway refuses a push it cannot size against the disk
    return hardware

"""Hardware report for ``hello`` and ``heartbeat`` (the shape ``clean_hardware`` in the server accepts)."""
from __future__ import annotations

import shutil
import subprocess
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


def collect_hardware() -> dict[str, Any]:
    return {
        "gpus": _gpus(),
        "cpu_threads": psutil.cpu_count(logical=True) or 1,
        "ram_total_gb": round(psutil.virtual_memory().total / 1024**3, 1),
    }

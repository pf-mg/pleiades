"""Hardware report for ``hello`` and ``heartbeat`` (the shape ``clean_hardware`` in the server accepts)."""
from __future__ import annotations

import shutil
import subprocess
from typing import Any

import psutil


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


def collect_hardware() -> dict[str, Any]:
    return {
        "gpus": _gpus(),
        "cpu_threads": psutil.cpu_count(logical=True) or 1,
        "ram_total_gb": round(psutil.virtual_memory().total / 1024**3, 1),
    }

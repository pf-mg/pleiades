"""Flags for child processes.

``pleiades-workerw.exe`` has no console, and Windows gives every console program it starts a new console
window unless ``CREATE_NO_WINDOW`` is set. Every child process of the agent uses ``NO_WINDOW``.
"""
from __future__ import annotations

import os
import subprocess

# 0 off Windows: ``creationflags=0`` is the default everywhere.
NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0

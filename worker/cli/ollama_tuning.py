"""Pure decisions for the Ollama runtime tuning that the Windows Installer applies.

The Installer reads ``nvidia-smi`` and the user environment, asks these functions what to write, and applies the
answer. Nothing here calls Ollama, the network or the environment. The only I/O is the Tuning_Record file.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, MutableMapping, Sequence

from . import state

TUNING_FILE = "tuning.json"

# Measured on 2026-12-18 (Ollama 0.40.23, RTX 5070): ``cuda_v13`` has only PTX for compute 12.0 and compiles at first
# use, ``cuda_v12`` has native sm_120a code. This table is the only place to change when a later Ollama ships native
# code for 12.0 in ``cuda_v13`` (see docs/operations.md).


@dataclass(frozen=True)
class BackendRule:
    min_compute_capability: tuple[int, int]
    measured_ollama_version: str
    backend: str


BACKEND_RULE = BackendRule(min_compute_capability=(12, 0), measured_ollama_version="0.40.23", backend="cuda_v12")

# The first answer after a clean installation must arrive within this time. It lies between the 16.2 s measured with
# cuda_v12 and an empty cache and the 122.7 s measured with cuda_v13.
FIRST_CHUNK_LIMIT_SECONDS: float = 30.0
FIRST_CHUNK_TIMEOUT_SECONDS: float = 180.0

VAR_LLM_LIBRARY = "OLLAMA_LLM_LIBRARY"
VAR_CACHE_MAXSIZE = "CUDA_CACHE_MAXSIZE"
VAR_KEEP_ALIVE = "OLLAMA_KEEP_ALIVE"
VAR_MAX_LOADED = "OLLAMA_MAX_LOADED_MODELS"
TUNING_VARIABLES = (VAR_LLM_LIBRARY, VAR_CACHE_MAXSIZE, VAR_KEEP_ALIVE, VAR_MAX_LOADED)

CUDA_CACHE_MAXSIZE_BYTES = "4294967296"

_CAPABILITY = re.compile(r"\s*(\d+)\.(\d+)\s*", re.ASCII)


def parse_compute_capability(text: str) -> tuple[int, int] | None:
    """``"12.0"`` -> ``(12, 0)``. Compared as integer pairs, so ``9.0`` < ``12.0``. Unparsable text gives ``None``."""
    match = _CAPABILITY.fullmatch(text)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


def prefer_cuda_v12(capabilities: Sequence[str], cuda_v12_exists: bool, rule: BackendRule = BACKEND_RULE) -> bool:
    """Yes when ``lib\\ollama\\cuda_v12`` exists and at least one parsable capability reaches the rule minimum."""
    if not cuda_v12_exists:
        return False
    for text in capabilities:
        parsed = parse_compute_capability(text)
        if parsed is not None and parsed >= rule.min_compute_capability:
            return True
    return False


@dataclass(frozen=True)
class VariablePlan:
    write: dict[str, str] = field(default_factory=dict)
    kept: dict[str, str] = field(default_factory=dict)


def build_variable_plan(prefer_v12: bool, existing: Mapping[str, str], nvidia_gpu_count: int) -> VariablePlan:
    """Which Tuning_Variables to write. A variable with a non-empty existing value is kept, whatever the value is.

    ``OLLAMA_MAX_LOADED_MODELS`` is always 1: there is no rule for another value.
    """
    candidates: dict[str, str] = {}
    if prefer_v12:
        candidates[VAR_LLM_LIBRARY] = BACKEND_RULE.backend
        candidates[VAR_CACHE_MAXSIZE] = CUDA_CACHE_MAXSIZE_BYTES
    if nvidia_gpu_count >= 1:
        candidates[VAR_MAX_LOADED] = "1"
        candidates[VAR_KEEP_ALIVE] = "-1"
    write: dict[str, str] = {}
    kept: dict[str, str] = {}
    for name, value in candidates.items():
        current = existing.get(name, "")
        if current:
            kept[name] = current
        else:
            write[name] = value
    return VariablePlan(write=write, kept=kept)


def first_chunk_verdict(seconds: float, limit: float = FIRST_CHUNK_LIMIT_SECONDS) -> Literal["within", "above"]:
    """``within`` exactly when the measured time is at most the limit. A time that is not a number is ``above``."""
    return "within" if seconds <= limit else "above"


@dataclass(frozen=True)
class TuningRecord:
    """What the Installer wrote: variable name -> value, and the Defender exclusion path when it added one.

    ``previous`` holds, for each recorded variable that had a value before the change, that value. A recorded variable
    that is absent from ``previous`` did not exist before, so reverting it removes it.
    """

    variables: dict[str, str] = field(default_factory=dict)
    defender_exclusion: str | None = None
    previous: dict[str, str] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {"variables": dict(self.variables)}
        if self.previous:
            data["previous"] = dict(self.previous)
        if self.defender_exclusion is not None:
            data["defender_exclusion"] = self.defender_exclusion
        return data


def read_record(path: Path) -> TuningRecord:
    """The record at ``path``. A missing or malformed file is an empty record."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return TuningRecord()
    if not isinstance(data, dict):
        return TuningRecord()
    raw = data.get("variables")
    variables = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(raw, dict) else {}
    exclusion = data.get("defender_exclusion")
    raw_prev = data.get("previous")
    previous = (
        {k: v for k, v in raw_prev.items() if k in variables and isinstance(v, str)} if isinstance(raw_prev, dict) else {}
    )
    return TuningRecord(variables, exclusion if isinstance(exclusion, str) else None, previous)


def write_record(path: Path, record: TuningRecord) -> None:
    """Write the record readable only by the current user."""
    state._atomic_write(path, json.dumps(record.to_json(), indent=2), private=True)


def record_path() -> Path:
    return state.state_dir() / TUNING_FILE


def apply_change_set(
    env: MutableMapping[str, str], changes: Mapping[str, str], opt_in: bool, record: TuningRecord | None = None
) -> TuningRecord:
    """Write ``changes`` into ``env`` only when the user opted in, and return the record that reverts them.

    Without the opt-in nothing is written and the record is returned unchanged. Only Tuning_Variables are written.
    A variable that an earlier run already recorded keeps its first ``previous`` value, so one revert restores the
    state from before any tuning.
    """
    record = record or TuningRecord()
    if not opt_in:
        return record
    variables = dict(record.variables)
    previous = dict(record.previous)
    for name, value in changes.items():
        if name not in TUNING_VARIABLES:
            continue
        if name not in variables and name in env:
            previous[name] = env[name]
        env[name] = value
        variables[name] = value
    return TuningRecord(variables, record.defender_exclusion, previous)


def revert_change_set(env: MutableMapping[str, str], record: TuningRecord) -> TuningRecord:
    """Undo the recorded changes. A variable whose value is no longer the recorded one was changed by the owner and is
    left alone. Returns the record of what was not reverted."""
    kept: dict[str, str] = {}
    kept_previous: dict[str, str] = {}
    for name, value in record.variables.items():
        if env.get(name) != value:
            kept[name] = value
            if name in record.previous:
                kept_previous[name] = record.previous[name]
        elif name in record.previous:
            env[name] = record.previous[name]
        else:
            del env[name]
    return TuningRecord(kept, record.defender_exclusion, kept_previous)

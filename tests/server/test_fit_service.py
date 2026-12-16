"""FitService with the memory store: refresh, offloaded, clearing and the warning log line.

"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Optional

from server.governance.allocation import Gpu, MemoryHardwareDirectory, WorkerHardware
from server.governance.fit import FITS, OFFLOADED, TOO_LARGE, UNKNOWN_VRAM, FitService, MemoryFitStore

LOGGER = "server.governance.fit"


@dataclass
class Profile:
    vram_gb: dict
    quantization: Optional[str] = None


class Profiles:
    def __init__(self, profiles: dict) -> None:
        self.profiles = profiles

    async def get_profile(self, model: str):
        return self.profiles.get(model)


def _service(gpus=(Gpu("g", 12.0, 12.0),), workers=("w1",)):
    store = MemoryFitStore()
    for worker in workers:
        store.set_models(worker, [("small", "ollama"), ("big", "ollama"), ("nofig", "ollama")])
    profiles = Profiles({"small": Profile({"ollama": 5.0}), "big": Profile({"ollama": 40.0}), "nofig": Profile({})})
    hardware = MemoryHardwareDirectory([WorkerHardware(w, tuple(gpus)) for w in workers])
    return FitService(store, profiles, hardware), store, profiles


async def _status(svc: FitService, worker: str = "w1") -> dict:
    return {r.model: r.status for r in await svc.list_for(worker)}


def _fit_lines(caplog, needle: str) -> list:
    return [r for r in caplog.records if r.name == LOGGER and needle in r.getMessage()]


def test_refresh_sets_status_for_every_row_and_logs_too_large_once(caplog) -> None:
    async def run() -> None:
        svc, _, _ = _service()
        caplog.set_level(logging.WARNING, logger=LOGGER)
        await svc.refresh("w1")
        await svc.refresh("w1")
        assert await _status(svc) == {"small": FITS, "big": TOO_LARGE, "nofig": UNKNOWN_VRAM}
        lines = _fit_lines(caplog, "model big")
        assert len(lines) == 1 and "too_large" in lines[0].getMessage()
        assert not _fit_lines(caplog, "model small") and not _fit_lines(caplog, "model nofig")

    asyncio.run(run())


def test_no_gpu_marks_everything_too_large() -> None:
    async def run() -> None:
        svc, _, _ = _service(gpus=())
        await svc.refresh("w1")
        assert set((await _status(svc)).values()) == {TOO_LARGE}

    asyncio.run(run())


def test_refresh_of_unknown_worker_or_without_rows_changes_nothing() -> None:
    async def run() -> None:
        svc, store, _ = _service()
        assert await svc.refresh("ghost") == []
        store.set_models("w2", [("small", "ollama")])  # rows, but the directory does not know w2
        rows = await svc.refresh("w2")
        assert [r.status for r in rows] == [UNKNOWN_VRAM]

    asyncio.run(run())


def test_refresh_logs_again_after_leaving_and_re_entering_too_large(caplog) -> None:
    async def run() -> None:
        svc, _, profiles = _service()
        caplog.set_level(logging.WARNING, logger=LOGGER)
        await svc.refresh("w1")
        profiles.profiles["big"] = Profile({"ollama": 4.0})
        await svc.refresh("w1")
        assert (await _status(svc))["big"] == FITS
        profiles.profiles["big"] = Profile({"ollama": 40.0})
        await svc.refresh("w1")
        assert len(_fit_lines(caplog, "model big")) == 2

    asyncio.run(run())


def test_offloaded_survives_refresh_until_cleared(caplog) -> None:
    async def run() -> None:
        svc, _, _ = _service()
        caplog.set_level(logging.WARNING, logger=LOGGER)
        await svc.refresh("w1")
        assert await svc.mark_offloaded("w1", "small", 0.6)
        await svc.mark_offloaded("w1", "small", 0.6)
        assert len(_fit_lines(caplog, "offloaded")) == 1
        await svc.refresh("w1")
        row = next(r for r in await svc.list_for("w1") if r.model == "small")
        assert row.status == OFFLOADED and row.residency == 0.6
        assert await svc.clear_offloaded("w1", ["small"]) == ["small"]
        assert (await _status(svc))["small"] == UNKNOWN_VRAM
        await svc.refresh("w1")
        assert (await _status(svc))["small"] == FITS

    asyncio.run(run())


def test_offloaded_warning_names_worker_model_and_reason_only(caplog) -> None:
    async def run() -> None:
        svc, _, _ = _service()
        caplog.set_level(logging.WARNING, logger=LOGGER)
        await svc.mark_offloaded("w1", "small", 0.25)
        (line,) = _fit_lines(caplog, "offloaded")
        message = line.getMessage()
        assert "w1" in message and "small" in message and "25%" in message

    asyncio.run(run())


def test_clear_offloaded_without_models_clears_all_and_leaves_other_rows() -> None:
    async def run() -> None:
        svc, _, _ = _service()
        await svc.refresh("w1")
        await svc.mark_offloaded("w1", "small", 0.5)
        await svc.mark_offloaded("w1", "big", 0.5)
        assert await svc.clear_offloaded("w1") == ["big", "small"]
        statuses = await _status(svc)
        assert statuses["small"] == UNKNOWN_VRAM and statuses["big"] == UNKNOWN_VRAM
        assert statuses["nofig"] == UNKNOWN_VRAM
        assert await svc.clear_offloaded("w1") == []

    asyncio.run(run())


def test_catalog_and_allocation_listeners_clear_offloaded() -> None:
    async def run() -> None:
        svc, _, _ = _service()
        await svc.refresh("w1")
        await svc.mark_offloaded("w1", "small", 0.5)
        await svc.on_model_changed("small")
        assert (await _status(svc))["small"] == FITS
        await svc.mark_offloaded("w1", "small", 0.5)
        await svc.on_allocation_changed("w1")
        assert (await _status(svc))["small"] == FITS

    asyncio.run(run())


def test_model_listener_only_touches_workers_with_that_model_and_that_model() -> None:
    async def run() -> None:
        svc, store, _ = _service(workers=("w1", "w2"))
        store.set_models("w3", [("other", "ollama")])
        await svc.refresh("w1")
        await svc.refresh("w2")
        await svc.mark_offloaded("w1", "small", 0.5)
        await svc.mark_offloaded("w1", "big", 0.5)
        await svc.mark_offloaded("w2", "small", 0.5)
        await svc.on_model_changed("small")
        assert (await _status(svc, "w1"))["small"] == FITS
        assert (await _status(svc, "w2"))["small"] == FITS
        assert (await _status(svc, "w1"))["big"] == OFFLOADED  # another model stays offloaded
        assert (await _status(svc, "w3")) == {"other": UNKNOWN_VRAM}

    asyncio.run(run())


def test_allocation_listener_only_touches_that_worker() -> None:
    async def run() -> None:
        svc, _, _ = _service(workers=("w1", "w2"))
        await svc.mark_offloaded("w1", "small", 0.5)
        await svc.mark_offloaded("w2", "small", 0.5)
        await svc.on_allocation_changed("w1")
        assert (await _status(svc, "w1"))["small"] == FITS
        assert (await _status(svc, "w2"))["small"] == OFFLOADED

    asyncio.run(run())


def test_refresh_all_covers_every_worker() -> None:
    async def run() -> None:
        svc, _, _ = _service(workers=("w1", "w2"))
        await svc.refresh_all()
        assert (await _status(svc, "w1"))["small"] == FITS
        assert (await _status(svc, "w2"))["big"] == TOO_LARGE

    asyncio.run(run())


def test_mark_offloaded_unknown_model_returns_false() -> None:
    async def run() -> None:
        svc, _, _ = _service()
        assert await svc.mark_offloaded("w1", "missing") is False

    asyncio.run(run())

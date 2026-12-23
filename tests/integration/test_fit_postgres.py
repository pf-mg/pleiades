"""Fit_Status storage, Model_Requests and the panel's fit columns on a real PostgreSQL."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import create_engine, text  # noqa: E402

from server.admin.reader import PostgresPanelReader  # noqa: E402
from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.governance.allocation import Gpu, MemoryHardwareDirectory, WorkerHardware  # noqa: E402
from server.governance.catalog import CatalogService, ModelState, PostgresCatalogStore  # noqa: E402
from server.governance.fit import FitService, PostgresFitStore  # noqa: E402


@pytest.fixture()
def engine(database_url):
    upgrade(database_url)
    eng = create_engine(sqlalchemy_url(database_url))
    with eng.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, token_hash, hardware, owner_email) '
                "VALUES ('w1', 'Box', 'online', 'h', '{}'::jsonb, 'ana@example')"
            )
        )
    yield eng
    eng.dispose()


def test_catalog_announce_stores_the_model_request_and_the_provisional_vram(database_url, engine):
    gib = 1024**3

    async def scenario():
        store = PostgresCatalogStore(database_url)
        service = CatalogService(store)
        entry = await service.announce(
            "big:8b", "ollama", size_bytes=5 * gib, worker_id="w1", owner_email="ana@example"
        )
        await service.announce("big:8b", "ollama", size_bytes=5 * gib, worker_id="w1", owner_email="ana@example")
        requests = await service.list_requests()
        profile = await service.get_profile("big:8b")
        return entry, requests, profile

    entry, requests, profile = asyncio.run(scenario())
    assert entry.state is ModelState.PENDING_APPROVAL
    assert [(r.model, r.worker_id, r.owner_email) for r in requests] == [("big:8b", "w1", "ana@example")]
    assert requests[0].provisional_vram_gb is not None and requests[0].provisional_vram_gb > 5
    assert profile.provisional and profile.vram_gb["ollama"] == requests[0].provisional_vram_gb
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."model_requests"')).scalar_one() == 1


def test_model_request_of_a_personal_worker_is_keyed_by_owner_user_id(database_url, engine):
    owner = "8a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    with engine.begin() as conn:
        conn.execute(text('UPDATE "pleiades"."workers" SET owner_user_id = CAST(:o AS uuid) WHERE id = \'w1\''), {"o": owner})

    async def scenario():
        service = CatalogService(PostgresCatalogStore(database_url))
        # The announcer passes only the User_Id; the label is read from the worker row.
        await service.announce("big:8b", "ollama", vram_gb=6, worker_id="w1", owner_user_id=owner)
        return await service.list_requests()

    [request] = asyncio.run(scenario())
    assert (request.model, request.owner_user_id, request.owner_email) == ("big:8b", owner, "ana@example")
    with engine.connect() as conn:
        stored = conn.execute(text('SELECT user_id::text FROM "pleiades"."model_requests"')).scalar_one()
    assert stored == owner


def test_fit_service_refreshes_marks_and_clears_offloaded_in_postgres(database_url, engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency) '
                "VALUES ('w1', 'small', 'ollama', 1), ('w1', 'huge', 'ollama', 1), ('w1', 'noprofile', 'ollama', 1)"
            )
        )

    class Profile:
        def __init__(self, gb):
            self.vram_gb = {"ollama": gb}

    class Profiles:
        async def get_profile(self, model):
            return {"small": Profile(4.0), "huge": Profile(40.0)}.get(model)

    hardware = MemoryHardwareDirectory([WorkerHardware("w1", (Gpu("g", 12.0, 12.0),))])
    service = FitService(PostgresFitStore(database_url), Profiles(), hardware)

    async def scenario():
        rows = await service.refresh("w1")
        by_model = {r.model: r for r in rows}
        assert {m: r.status for m, r in by_model.items()} == {
            "small": "fits", "huge": "too_large", "noprofile": "unknown_vram",
        }  # fmt: skip
        assert by_model["small"].required_gb == 4.0 and by_model["small"].usable_gb == 12.0
        assert await service.mark_offloaded("w1", "small", 0.5) is True
        # A refresh leaves the offloaded row alone.
        assert {r.model: r.status for r in await service.refresh("w1")}["small"] == "offloaded"
        assert await service._store.worker_ids("small") == ["w1"]
        assert await service._store.worker_ids("nothing") == []
        assert await service._store.clear_offloaded("w1", ["small"]) == ["small"]
        assert {r.model: r.status for r in await service.list_for("w1")}["small"] == "unknown_vram"
        return {r.model: r.status for r in await service.refresh("w1")}

    assert asyncio.run(scenario())["small"] == "fits"


def test_the_panel_reader_returns_the_fit_columns(database_url, engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status, '
                "fit_reason, required_vram_gb, usable_vram_gb, gpu_residency, fit_checked_at) "
                "VALUES ('w1', 'm1', 'ollama', 1, 'offloaded', 'part in RAM', 9.5, 12, 0.5, now())"
            )
        )
    reader = PostgresPanelReader(database_url)
    try:
        workers = asyncio.run(reader.workers(datetime.now(timezone.utc) - timedelta(days=1)))
    finally:
        reader.dispose()
    model = workers[0]["models"][0]
    assert (model["fit_status"], model["fit_reason"], model["required_vram_gb"]) == ("offloaded", "part in RAM", 9.5)
    assert (model["usable_vram_gb"], model["gpu_residency"]) == (12.0, 0.5)
    assert model["fit_checked_at"]

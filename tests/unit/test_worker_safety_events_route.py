"""``GET /pleiades/admin/workers/{id}/safety-events`` (spec distributed-inference-workers, task 15.4)."""
from __future__ import annotations

from typing import Any, Optional

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from server.admin.worker_safety_events import EVENT_LIMIT, SafetyEventsService, build_router
from server.errors import install_error_handlers

ADMIN = "admin@example"


class Reader:
    def __init__(self) -> None:
        self.events = {
            "w1": [{"id": i, "kind": "vram_low", "model": "m:1", "detail": {"free_gb": 0.4}, "created_at": None} for i in range(80, 0, -1)],
            "w2": [],
        }
        self.limits: list[int] = []

    async def safety_events(self, worker_id: str, limit: int) -> Optional[list[dict[str, Any]]]:
        self.limits.append(limit)
        rows = self.events.get(worker_id)
        return None if rows is None else rows[:limit]


def client(reader: Reader, admin=lambda: ADMIN) -> TestClient:
    app = FastAPI()
    app.include_router(build_router(SafetyEventsService(reader), admin_dependency=admin))
    install_error_handlers(app)
    return TestClient(app)


def test_returns_the_newest_events_up_to_the_limit() -> None:
    reader = Reader()
    body = client(reader).get("/pleiades/admin/workers/w1/safety-events").json()
    assert body["worker_id"] == "w1"
    assert body["limit"] == EVENT_LIMIT
    assert len(body["events"]) == EVENT_LIMIT
    assert body["events"][0]["id"] == 80
    assert reader.limits == [EVENT_LIMIT]


def test_a_worker_without_events_answers_an_empty_list() -> None:
    assert client(Reader()).get("/pleiades/admin/workers/w2/safety-events").json()["events"] == []


def test_an_unknown_worker_is_a_404_worker_not_found() -> None:
    response = client(Reader()).get("/pleiades/admin/workers/nope/safety-events")
    assert response.status_code == 404
    assert response.json()["error"] == "worker_not_found"


def test_a_caller_that_is_not_an_admin_is_refused() -> None:
    def deny() -> str:
        raise HTTPException(403, detail={"code": "forbidden", "message": "Not an administrator."})

    assert client(Reader(), admin=deny).get("/pleiades/admin/workers/w1/safety-events").status_code == 403


@pytest.mark.parametrize("method", ["post", "put", "delete"])
def test_the_route_is_read_only(method: str) -> None:
    assert getattr(client(Reader()), method)("/pleiades/admin/workers/w1/safety-events").status_code == 405

"""Properties 14 and 15: the Worker_List selectors and the Models tab join.

Spec worker-model-push-and-panel, design Correctness Properties 14 (Worker_List filter, search and sort) and 15 (Models
tab three-way join). The Panel functions are TypeScript, so Hypothesis drives the real modules through Node (which
strips the types itself). The server-side join is checked with the same property and against the Panel function.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from server.admin.worker_models_join import join_worker_models

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "gateway" / "litellm" / "ui" / "litellm-dashboard" / "src" / "components" / "pleiades"
SELECTORS = str(PANEL / "workerListSelectors.ts")
JOIN = str(PANEL / "workerModelsJoin.ts")
SETTINGS = settings(max_examples=150, deadline=None)

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


class Node:
    def __init__(self) -> None:
        self.process = subprocess.Popen(
            ["node", str(Path(__file__).with_name("ts_runner.mjs"))],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )

    def call(self, module: str, fn: str, *args):
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(json.dumps({"module": module, "fn": fn, "args": list(args)}) + "\n")
        self.process.stdin.flush()
        answer = json.loads(self.process.stdout.readline())
        assert "error" not in answer, answer["error"]
        return answer["ok"]

    def close(self) -> None:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.close()
        self.process.wait(timeout=10)
        self.process.stdout.close()


@pytest.fixture(scope="module")
def node():
    runner = Node()
    yield runner
    runner.close()


# -- Property 14 --------------------------------------------------------------------------------------------------

BASE = datetime(2030, 1, 1, tzinfo=timezone.utc)
NAMES = st.text(alphabet="abcDEF-_ 01", min_size=1, max_size=6)
MODELS = st.lists(st.text(alphabet="abcxyz:.0123456789-", min_size=1, max_size=8), max_size=3)


@st.composite
def worker_rows(draw):
    state = draw(st.sampled_from(["online", "offline", "paused", "revoked"]))
    beat = draw(st.one_of(st.none(), st.integers(0, 10_000)))
    return {
        "id": draw(st.uuids()).hex[:8],
        "name": draw(NAMES),
        "state": state,
        "owner_label": draw(st.one_of(st.none(), NAMES)),
        "models": draw(MODELS),
        "outdated": draw(st.booleans()),
        "last_heartbeat_at": None if beat is None else (BASE + timedelta(seconds=beat)).isoformat(),
        "vram_total_gb": draw(st.integers(0, 80)),
        "paused": draw(st.booleans()),
    }


@st.composite
def queries(draw):
    query = {
        "search": draw(st.one_of(st.just(""), st.text(alphabet="abcDEF-_ 01xyz:", max_size=3))),
        "state": draw(st.sampled_from(["all", "online", "offline", "paused", "revoked"])),
        "ownership": draw(st.sampled_from(["all", "shared", "personal"])),
        "outdatedOnly": draw(st.booleans()),
        "sort": draw(st.sampled_from(["status", "name", "heartbeat", "vram"])),
    }
    order = draw(st.sampled_from([None, "asc", "desc"]))
    if order:
        query["order"] = order
    return query


def is_online(row):
    return row["state"] in ("online", "paused")


def state_ok(row, state):
    return {
        "all": True,
        "online": is_online(row) and not row["paused"],
        "offline": row["state"] == "offline",
        "paused": row["paused"] and row["state"] != "revoked",
        "revoked": row["state"] == "revoked",
    }[state]


def beat_of(row):
    return -1 if row["last_heartbeat_at"] is None else datetime.fromisoformat(row["last_heartbeat_at"]).timestamp()


def key_of(row, sort):
    if sort == "name":
        return (row["name"].lower(),)
    if sort == "heartbeat":
        return (beat_of(row),)
    if sort == "vram":
        return (row["vram_total_gb"],)
    return (not is_online(row), row["name"].lower())


@SETTINGS
@given(st.lists(worker_rows(), max_size=25, unique_by=lambda r: r["id"]), queries())
def test_property_14_worker_list_filter_search_and_sort(node, rows, query):
    """**Validates: Requirements 16.3, 16.5**"""
    result = node.call(SELECTORS, "selectWorkers", rows, query)

    needle = query["search"].strip().lower()
    for row in result:
        assert state_ok(row, query["state"])
        if query["ownership"] != "all":
            assert (row["owner_label"] is not None) == (query["ownership"] == "personal")
        assert row["outdated"] or not query["outdatedOnly"]
        haystack = [row["name"], row["owner_label"] or "", *row["models"]]
        assert needle == "" or any(needle in text.lower() for text in haystack)

    expected = [
        r
        for r in rows
        if state_ok(r, query["state"])
        and (query["ownership"] == "all" or (r["owner_label"] is not None) == (query["ownership"] == "personal"))
        and (r["outdated"] or not query["outdatedOnly"])
        and (needle == "" or any(needle in text.lower() for text in [r["name"], r["owner_label"] or "", *r["models"]]))
    ]
    assert sorted(r["id"] for r in result) == sorted(r["id"] for r in expected)

    sort = query["sort"]
    order = query.get("order") or ("desc" if sort in ("heartbeat", "vram") else "asc")
    keys = [key_of(r, sort) for r in result]
    if sort == "status":
        assert [k[0] for k in keys] == sorted(k[0] for k in keys)
        for left, right in zip(result, result[1:]):
            if is_online(left) == is_online(right) and order == "asc":
                assert left["name"].lower() <= right["name"].lower()
    else:
        ordered = sorted(keys, reverse=(order == "desc"))
        assert keys == ordered
        if sort == "name":
            for left, right in zip(result, result[1:]):
                if left["name"].lower() == right["name"].lower():
                    assert is_online(left) or not is_online(right)


# -- Property 15 --------------------------------------------------------------------------------------------------

MODEL_NAMES = st.text(alphabet="abcABC:.-0123", min_size=1, max_size=5)
FIT = st.sampled_from([None, "fits", "too_large", "offloaded"])


@st.composite
def three_sets(draw):
    installed = [
        {"model": name, "size_bytes": draw(st.one_of(st.none(), st.integers(1, 10**10)))}
        for name in draw(st.lists(MODEL_NAMES, max_size=6))
    ]
    allocated = [{"model": name} for name in draw(st.lists(MODEL_NAMES, max_size=6))]
    announced = [
        {
            "model": name,
            "runtime": draw(st.sampled_from(["ollama", "vllm"])),
            "loaded": draw(st.booleans()),
            "max_concurrency": draw(st.integers(1, 4)),
            "fit_status": draw(FIT),
            "fit_reason": None,
            "required_vram_gb": draw(st.one_of(st.none(), st.integers(1, 40))),
            "usable_vram_gb": draw(st.one_of(st.none(), st.integers(1, 40))),
            "gpu_residency": None,
            "fit_checked_at": None,
        }
        for name in draw(st.lists(MODEL_NAMES, max_size=6))
    ]
    return installed, allocated, announced


def check_join(rows, installed, allocated, announced):
    names_in = {r["model"] for r in installed}, {r["model"] for r in allocated}, {r["model"] for r in announced}
    all_names = names_in[0] | names_in[1] | names_in[2]
    assert sorted(r["model"] for r in rows) == sorted(all_names)
    assert len({r["model"] for r in rows}) == len(rows)
    for row in rows:
        assert row["installed"] == (row["model"] in names_in[0])
        assert row["allocated"] == (row["model"] in names_in[1])
        assert row["announced"] == (row["model"] in names_in[2])


@SETTINGS
@given(three_sets())
def test_property_15_models_tab_three_way_join_on_the_panel(node, sets):
    """**Validates: Requirements 17.3**"""
    installed, allocated, announced = sets
    check_join(node.call(JOIN, "joinWorkerModels", installed, allocated, announced), installed, allocated, announced)


@SETTINGS
@given(three_sets())
def test_property_15_models_tab_three_way_join_on_the_gateway(node, sets):
    """**Validates: Requirements 17.3**"""
    installed, allocated, announced = sets
    rows = join_worker_models(installed, allocated, announced)
    check_join(rows, installed, allocated, announced)
    panel_rows = node.call(JOIN, "joinWorkerModels", installed, allocated, announced)
    assert [(r["model"], r["installed"], r["allocated"], r["announced"], r["size_bytes"], r["runtime"]) for r in rows] == [
        (r["model"], r["installed"], r["allocated"], r["announced"], r["size_bytes"], r["runtime"]) for r in panel_rows
    ]

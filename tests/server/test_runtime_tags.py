"""Runtime_Tag persistence and dispatcher safety (worker-runtimes, task 10.5).

hypothesis is not a dev dependency, so the properties run on seeded random
generation with at least 100 iterations each.

**Validates: Requirements 6.4, 6.7, 6.8, 8.12**
"""

import random

import pytest

from server.workers.worker import aggregated_models_logic, heartbeat_logic, register_logic
from server.legacy.database import Base, SessionLocal, engine
from server.governance.model_governance import runtime_safe
from server.legacy.models_orm import Worker, WorkerModel
from server.scheduler.worker_selector import select_worker

ITERATIONS = 150
RUNTIMES = ("ollama", "vllm")
MODEL_POOL = ["qwen", "mistral", "llama3", "phi", "gemma", "m-1", "model:7b"]


@pytest.fixture
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _reset(db):
    db.rollback()
    for table in reversed(Base.metadata.sorted_tables):
        db.execute(table.delete())
    db.commit()


def _stored(db, worker_id):
    return {(m.model_name, m.runtime) for m in db.query(WorkerModel).filter(WorkerModel.worker_id == worker_id)}


def _readback(db, worker_id):
    """(model, runtime) pairs read through the administrative listing."""
    return {(e["model_name"], rt) for e in aggregated_models_logic(db, worker_id) for rt in e["runtimes"]}


def test_property_15_runtime_tag_round_trip(db):
    """Property 15: heartbeat `models` runtimes come back unchanged."""
    rng = random.Random(1515)
    for i in range(ITERATIONS):
        _reset(db)
        wid = f"w{i}"
        register_logic(db, {"worker_id": wid, "local_api_url": "http://127.0.0.1:1"})
        sent = {(n, rt) for n in rng.sample(MODEL_POOL, rng.randint(1, len(MODEL_POOL))) for rt in RUNTIMES if rng.random() < 0.5}
        if not sent:
            sent = {(MODEL_POOL[0], rng.choice(RUNTIMES))}
        models = [{"name": n, "runtime": rt} for n, rt in sent]
        rng.shuffle(models)
        heartbeat_logic(db, {"worker_id": wid, "models": models})
        assert _stored(db, wid) == sent
        assert _readback(db, wid) == sent


def test_property_17_legacy_heartbeat_assumes_ollama(db):
    """Property 17: heartbeat with only `local_models` is tagged `ollama`."""
    rng = random.Random(1717)
    for i in range(ITERATIONS):
        _reset(db)
        wid = f"w{i}"
        register_logic(db, {"node_id": wid})
        names = rng.sample(MODEL_POOL, rng.randint(0, len(MODEL_POOL)))
        heartbeat_logic(db, {"node_id": wid, "local_models": names})
        assert _stored(db, wid) == {(n, "ollama") for n in names}


def test_legacy_register_without_models_uses_ollama(db):
    register_logic(db, {"node_id": "old", "local_models": ["qwen"], "ollama_security": {"safe_to_use": True}})
    assert _stored(db, "old") == {("qwen", "ollama")}


def test_invalid_runtime_rejected(db):
    from fastapi import HTTPException

    register_logic(db, {"worker_id": "w"})
    with pytest.raises(HTTPException) as exc:
        heartbeat_logic(db, {"worker_id": "w", "models": [{"name": "qwen", "runtime": "tgi"}]})
    assert exc.value.status_code == 422
    assert _stored(db, "w") == set()


def test_property_30_dispatcher_only_selects_safe_runtime(db):
    """Property 30: a selected Worker has a safe runtime serving the model."""
    rng = random.Random(3030)
    for _ in range(ITERATIONS):
        _reset(db)
        model = "qwen"
        expected_safe = set()
        for w in range(rng.randint(0, 5)):
            wid = f"w{w}"
            served = [rt for rt in RUNTIMES if rng.random() < 0.6]
            security = {rt: {"safe_to_use": rng.random() < 0.5} for rt in RUNTIMES}
            register_logic(
                db,
                {
                    "worker_id": wid,
                    "local_api_url": f"http://127.0.0.1:{9000 + w}",
                    "models": [{"name": model, "runtime": rt} for rt in served],
                    "locally_shared_models": [model],
                    "security": security,
                },
            )
            if any(security[rt]["safe_to_use"] for rt in served):
                expected_safe.add(wid)
        chosen = select_worker(db, model)
        if not expected_safe:
            assert chosen is None
        else:
            assert chosen is not None and chosen.worker_id in expected_safe
            rows = db.query(WorkerModel).filter(WorkerModel.worker_id == chosen.worker_id, WorkerModel.model_name == model).all()
            assert any(runtime_safe(chosen, r.runtime) for r in rows)


def test_dispatcher_ignores_safe_runtime_not_serving_model(db):
    """Only vllm is safe, but the model is served by ollama: not selectable."""
    register_logic(
        db,
        {
            "worker_id": "w",
            "local_api_url": "http://127.0.0.1:9000",
            "models": [{"name": "qwen", "runtime": "ollama"}],
            "locally_shared_models": ["qwen"],
            "security": {"ollama": {"safe_to_use": False}, "vllm": {"safe_to_use": True}},
        },
    )
    assert select_worker(db, "qwen") is None


def test_legacy_worker_heartbeat_unchanged_whitelist(db):
    """Old Worker (no `models`, `ollama_security`) is selectable; whitelist flag is runtime-independent."""
    from server.legacy.models_orm import CentralModelWhitelist

    db.add(CentralModelWhitelist(model_id="m1", model_name="qwen", display_name="Qwen", status="approved", is_enabled=True))
    db.commit()
    register_logic(
        db,
        {
            "node_id": "old",
            "local_api_url": "http://127.0.0.1:9000",
            "local_models": ["qwen", "other"],
            "locally_shared_models": ["qwen", "other"],
            "ollama_security": {"safe_to_use": True},
        },
    )
    heartbeat_logic(db, {"node_id": "old", "local_models": ["qwen", "other"], "locally_shared_models": ["qwen", "other"], "ollama_security": {"safe_to_use": True}})
    allowed = {m.model_name: m.centrally_allowed for m in db.query(WorkerModel).filter(WorkerModel.worker_id == "old")}
    assert allowed == {"qwen": True, "other": False}
    assert select_worker(db, "qwen").worker_id == "old"
    assert db.get(Worker, "old").vllm_safe_to_use is False


def test_admin_detected_models_carry_runtime_tag(db):
    """`/admin/models/detected` entries show the runtime tag (preferred first, then all)."""
    from server.governance.model_governance import detected_models

    register_logic(db, {"worker_id": "a", "models": [{"name": "qwen", "runtime": "vllm"}, {"name": "phi", "runtime": "ollama"}]})
    register_logic(db, {"worker_id": "b", "models": [{"name": "qwen", "runtime": "ollama"}]})
    by_name = {e["model_name"]: e for e in detected_models(db)}
    assert by_name["phi"]["runtime"] == "ollama" and by_name["phi"]["runtimes"] == ["ollama"]
    assert by_name["qwen"]["runtime"] == "ollama" and by_name["qwen"]["runtimes"] == ["ollama", "vllm"]


def _random_pairs(rng):
    """Arbitrary (model, runtime) set, possibly empty."""
    return {(n, rt) for n in rng.sample(MODEL_POOL, rng.randint(0, len(MODEL_POOL))) for rt in RUNTIMES if rng.random() < 0.5}


def test_property_31_stored_set_equals_announced(db):
    """Property 31: stored (model, runtime) set equals the announced one.

    **Validates: Requirements 6.4, 6.7**
    """
    rng = random.Random(3131)
    for i in range(ITERATIONS):
        _reset(db)
        wid, other = f"w{i}", f"other{i}"
        register_logic(db, {"worker_id": wid})
        register_logic(db, {"worker_id": other})
        other_pairs = _random_pairs(rng)
        heartbeat_logic(db, {"worker_id": other, "models": [{"name": n, "runtime": rt} for n, rt in other_pairs]})
        assert _stored(db, other) == other_pairs

        expected = set()
        for _ in range(rng.randint(1, 6)):
            kind = rng.choice(("models", "legacy", "none", "both"))
            body = {"worker_id": wid}
            if kind in ("models", "both"):
                pairs = _random_pairs(rng)  # may be empty
                models = [{"name": n, "runtime": rt} for n, rt in pairs]
                rng.shuffle(models)
                body["models"] = models
                if kind == "both":
                    body["local_models"] = rng.sample(MODEL_POOL, rng.randint(0, len(MODEL_POOL)))
                expected = set(pairs)
            elif kind == "legacy":
                names = rng.sample(MODEL_POOL, rng.randint(0, len(MODEL_POOL)))
                body["local_models"] = names
                expected = {p for p in expected if p[1] != "ollama"} | {(n, "ollama") for n in names}
            before = _stored(db, wid)
            heartbeat_logic(db, body)
            after = _stored(db, wid)
            assert after == expected
            if kind == "none":
                assert after == before
            if kind == "legacy":
                assert {p for p in after if p[1] == "vllm"} == {p for p in before if p[1] == "vllm"}
            assert _stored(db, other) == other_pairs

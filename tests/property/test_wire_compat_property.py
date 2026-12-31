"""Wire compatibility of the Worker protocol (Property 1).

Added unknown fields and unknown capability names do not change what the parser returns. ``hello.runtimes``
accepts names or objects and yields the same runtime names. An unknown message type is not a protocol error.
"""
from __future__ import annotations

import copy
import json
from dataclasses import replace
from typing import Any

from hypothesis import given, settings, strategies as st

from server.workers import protocol as proto

# Keys start with "x_", so they never collide with a field the protocol reads.
unknown_key = st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=8).map(lambda s: "x_" + s)
json_value = st.recursive(
    st.none() | st.booleans() | st.integers(-1000, 1000) | st.text(max_size=10),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner, max_size=3),
    max_leaves=6,
)
extras = st.dictionaries(unknown_key, json_value, max_size=3)

model_name = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789:-.", min_size=1, max_size=20)
runtime_name = st.sampled_from(proto.SUPPORTED_RUNTIMES)


@st.composite
def model_objects(draw) -> dict[str, Any]:
    model: dict[str, Any] = {"name": draw(model_name), "runtime": draw(runtime_name)}
    if draw(st.booleans()):
        model["loaded"] = draw(st.booleans())
    if draw(st.booleans()):
        model["max_concurrency"] = draw(st.integers(1, proto.MAX_CONCURRENCY))
    if draw(st.booleans()):
        model["context_loaded"] = draw(st.integers(1, 10**6))
    if draw(st.booleans()):
        model["size_bytes"] = draw(st.integers(0, 10**12))
    if draw(st.booleans()):
        model["fit_basis"] = "gpu"
    if draw(st.booleans()):
        model["state"] = draw(st.sampled_from(proto.MODEL_STATES))
    if draw(st.booleans()):
        model["format"] = "gguf"
    return model


@st.composite
def runtime_entries(draw) -> Any:
    name = draw(runtime_name)
    if draw(st.booleans()):
        return name
    entry: dict[str, Any] = {"name": name}
    if draw(st.booleans()):
        entry["version"] = draw(st.text(alphabet="0123456789.", min_size=1, max_size=8))
    if draw(st.booleans()):
        entry["managed"] = draw(st.booleans())
    if draw(st.booleans()):
        entry["backend"] = draw(st.sampled_from(["cuda", "rocm"]))
    return entry


KNOWN_CAPABILITIES = list(proto.REQUIRED_CAPABILITIES)


@st.composite
def hellos(draw) -> dict[str, Any]:
    message: dict[str, Any] = {
        "type": "hello",
        "version": draw(st.text(alphabet="0123456789.", min_size=1, max_size=8)),
        "runtimes": draw(st.lists(runtime_entries(), max_size=4)),
        "models": draw(st.lists(model_objects(), max_size=5)),
        "capabilities": draw(st.lists(st.sampled_from(KNOWN_CAPABILITIES), unique=True, max_size=3)),
        "mode": draw(st.sampled_from(proto.MODES)),
        "hardware": {
            "gpus": [
                {"name": "GPU", "vram_total_gb": draw(st.integers(1, 80)), "vram_free_gb": draw(st.integers(0, 80))}
                for _ in range(draw(st.integers(0, 2)))
            ]
        },
        "security": {"runtimes": {"ollama": {"ok": True, "issues": []}}},
    }
    return message


def _extend(draw_extras, message: dict[str, Any]) -> dict[str, Any]:
    """Add unknown fields at the top level, in every model, runtime object, GPU and security report."""
    extended = copy.deepcopy(message)
    extended.update(draw_extras())
    for model in extended["models"]:
        model.update(draw_extras())
    extended["runtimes"] = [
        {**r, **draw_extras()} if isinstance(r, dict) else r for r in extended["runtimes"]
    ]
    for gpu in extended["hardware"]["gpus"]:
        gpu.update(draw_extras())
    extended["hardware"].update(draw_extras())
    extended["security"]["runtimes"]["ollama"].update(draw_extras())
    return extended


@settings(max_examples=100, deadline=None)
@given(hellos(), st.data(), st.lists(st.text(alphabet="abcdefghij_", min_size=1, max_size=12).map(lambda s: "x_" + s), max_size=5, unique=True))
def test_unknown_fields_and_capabilities_do_not_change_hello(message, data, unknown_caps) -> None:
    """**Validates: Requirements 1.6, 6.1, 13.2, 13.6**"""
    original = proto.parse_hello(message)
    extended_message = _extend(lambda: data.draw(extras), message)
    extended_message["capabilities"] = list(message["capabilities"]) + unknown_caps
    extended = proto.parse_hello(extended_message)

    assert extended.capabilities == original.capabilities | frozenset(unknown_caps)
    assert proto.missing_capabilities(extended) == proto.missing_capabilities(original)
    assert replace(extended, capabilities=original.capabilities) == original


@settings(max_examples=100, deadline=None)
@given(st.lists(runtime_entries(), max_size=5))
def test_runtimes_as_names_or_objects_give_the_same_names(entries) -> None:
    """**Validates: Requirements 1.6, 6.1, 13.2, 13.6**"""
    def names_of(entry: Any) -> str:
        return entry if isinstance(entry, str) else entry["name"]

    as_names = proto.parse_hello({"type": "hello", "runtimes": [names_of(e) for e in entries]})
    as_objects = proto.parse_hello({"type": "hello", "runtimes": [{"name": names_of(e)} for e in entries]})
    mixed = proto.parse_hello({"type": "hello", "runtimes": entries})

    expected = tuple(dict.fromkeys(names_of(e) for e in entries))
    assert as_names.runtimes == as_objects.runtimes == mixed.runtimes == expected
    assert tuple(i.name for i in mixed.runtime_info) == expected


@settings(max_examples=100, deadline=None)
@given(
    st.lists(model_objects(), max_size=4),
    st.dictionaries(unknown_key, json_value, max_size=3),
    st.dictionaries(unknown_key, json_value, max_size=3),
)
def test_unknown_fields_do_not_change_models_and_heartbeat(models, top_extra, item_extra) -> None:
    """**Validates: Requirements 6.1, 13.2, 13.6**"""
    plain = {"type": "models", "models": models}
    extended = {**plain, **top_extra, "models": [{**m, **item_extra} for m in models]}
    assert proto.parse_models(extended) == proto.parse_models(plain)

    beat = {"type": "heartbeat", "load": 0.5, "safety": {"state": "ok", "free_vram_gb": 3}}
    beat_extended = {**beat, **top_extra, "safety": {**beat["safety"], **item_extra}}
    assert proto.parse_heartbeat(beat_extended) == proto.parse_heartbeat(beat)


@settings(max_examples=100, deadline=None)
@given(
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz_", min_size=1, max_size=20).map(lambda s: "zz_" + s),
    extras,
)
def test_unknown_message_type_is_not_a_protocol_error(kind, fields) -> None:
    """**Validates: Requirements 13.6**"""
    raw = json.dumps({**fields, "type": kind})
    message = proto.parse_message(raw)
    assert message["type"] == kind
    known = {
        proto.HELLO, proto.HEARTBEAT, proto.READY, proto.MODELS, proto.ALLOCATION_RESULT, proto.BENCHMARK_RESULT,
        proto.MODEL_PUSH_PROGRESS, proto.MODEL_PUSH_RESULT, proto.MODEL_REMOVE_RESULT, proto.AGENT_UPDATE_STATUS,
        proto.SAFETY_EVENT,
    } | proto.JOB_EVENT_TYPES
    assert kind not in known

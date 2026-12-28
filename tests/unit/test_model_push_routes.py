"""Curated_List loader and the admin routes ``model-lookup`` and ``curated-models``."""
from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from server.app import ADMIN, route_class
from server.errors import install_error_handlers
from server.workers.curated_models import (
    DEFAULT_CURATED_FILE,
    MAX_CURATED_ENTRIES,
    curated_path,
    load_curated_list,
    parse_curated_list,
)
from server.workers.model_push import parse_model_reference
from server.workers.model_push_routes import build_router
from server.workers.model_registry import MetadataCache, OverheadConfig, RegistryReader

CONFIG_DIGEST = "sha256:" + "a" * 64


def registry_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if "/manifests/missing" in path:
        return httpx.Response(404)
    if "/manifests/down" in path:
        raise httpx.ConnectError("down")
    if "/manifests/" in path:
        cloud = "cloud" in path
        size = 0 if cloud else 5_000_000_000
        return httpx.Response(
            200,
            json={
                "config": {"digest": CONFIG_DIGEST, "size": 487},
                "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "b" * 64, "size": size}],
            },
        )
    return httpx.Response(200, json={"model_type": "8.2B", "file_type": "Q4_K_M"})


def make_app(*, enabled=True, admin=lambda: "admin@example", curated=None):
    reader = RegistryReader(
        httpx.AsyncClient(transport=httpx.MockTransport(registry_handler)), MetadataCache(), enabled=enabled
    )
    app = FastAPI()
    app.include_router(build_router(reader, OverheadConfig(), curated=curated or (lambda: ["a:1", "b:2"]), admin_dependency=admin))
    install_error_handlers(app)
    return TestClient(app)


# --- Curated_List loader ----------------------------------------------------------------------


def test_the_shipped_curated_list_is_valid_and_within_the_limit():
    models = load_curated_list(DEFAULT_CURATED_FILE)
    assert 0 < len(models) <= MAX_CURATED_ENTRIES
    assert all(parse_model_reference(m) is not None for m in models)
    document = json.loads(DEFAULT_CURATED_FILE.read_text(encoding="utf-8"))
    assert len(models) == len(document["models"])  # nothing in the shipped file is ignored


def test_invalid_entries_are_ignored_and_only_their_position_is_logged(caplog):
    caplog.set_level(logging.WARNING)
    secret = "Bad Entry With Secret-Token"
    models = parse_curated_list({"models": ["good:1", secret, 42, "https://x/y", "good:1", "also-good"]})
    assert models == ["good:1", "also-good"]
    text = caplog.text
    assert "position 1" in text and "position 2" in text and "position 3" in text
    assert "Secret" not in text and "https" not in text


def test_the_list_is_cut_at_fifty_entries():
    models = parse_curated_list({"models": [f"m{i}:1" for i in range(80)]})
    assert models == [f"m{i}:1" for i in range(50)]


@pytest.mark.parametrize("document", [None, 5, "x", {"models": "x"}, {"other": []}])
def test_a_document_without_a_list_gives_an_empty_list(document):
    assert parse_curated_list(document) == []


def test_a_bare_list_is_accepted():
    assert parse_curated_list(["a:1"]) == ["a:1"]


def test_missing_or_broken_files_give_an_empty_list(tmp_path):
    assert load_curated_list(tmp_path / "none.json") == []
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert load_curated_list(broken) == []
    big = tmp_path / "big.json"
    big.write_text(" " * (300 * 1024), encoding="utf-8")
    assert load_curated_list(big) == []


def test_the_file_can_be_changed_by_the_environment(tmp_path):
    custom = tmp_path / "list.json"
    custom.write_text(json.dumps({"models": ["x:1"]}), encoding="utf-8")
    assert curated_path({"PLEIADES_CURATED_MODELS_FILE": str(custom)}) == custom
    assert curated_path({}) == DEFAULT_CURATED_FILE
    assert load_curated_list(custom) == ["x:1"]


# --- routes -----------------------------------------------------------------------------------


def test_model_lookup_answers_size_parameters_quantization_and_estimate():
    body = make_app().get("/pleiades/admin/model-lookup", params={"model": "qwen3:8b"}).json()
    assert body["enabled"] is True and body["tag"] == "8b" and body["downloadable"] is True and body["cloud"] is False
    assert body["download_bytes"] == 5_000_000_000 + 487
    assert body["parameter_billions"] == pytest.approx(8.2) and body["quantization"] == "Q4_K_M"
    assert body["vram"]["source"] == "registry" and body["vram"]["gb"] > 4.6


def test_model_lookup_flags_a_manifest_with_nothing_to_download_as_cloud():
    body = make_app().get("/pleiades/admin/model-lookup", params={"model": "gpt-oss:cloud-tag"}).json()
    assert body["downloadable"] is False and body["cloud"] is True and body["vram"] is None


def test_model_lookup_refuses_an_invalid_reference_before_any_registry_call():
    response = make_app().get("/pleiades/admin/model-lookup", params={"model": "http://x/y"})
    assert response.status_code == 400 and response.json()["details"]["reason"] == "invalid_model_reference"


def test_model_lookup_unknown_model_and_unreachable_registry():
    client = make_app()
    missing = client.get("/pleiades/admin/model-lookup", params={"model": "x:missing"})
    assert missing.status_code == 404 and missing.json()["details"]["reason"] == "model_not_found"
    down = client.get("/pleiades/admin/model-lookup", params={"model": "x:down"})
    assert down.status_code == 503 and down.json()["details"]["reason"] == "registry_unreachable"


def test_model_lookup_with_the_reader_disabled_reports_unknown_figures():
    body = make_app(enabled=False).get("/pleiades/admin/model-lookup", params={"model": "qwen3:8b"}).json()
    assert body["enabled"] is False and body["vram"] is None and body["download_bytes"] is None


def test_curated_models_route_returns_the_list():
    assert make_app().get("/pleiades/admin/curated-models").json() == {"models": ["a:1", "b:2"]}


def test_curated_models_default_loader_reads_the_data_file():
    reader = RegistryReader(httpx.AsyncClient(transport=httpx.MockTransport(registry_handler)), MetadataCache())
    app = FastAPI()
    app.include_router(build_router(reader, admin_dependency=lambda: "admin@example"))
    models = TestClient(app).get("/pleiades/admin/curated-models").json()["models"]
    assert models == load_curated_list(DEFAULT_CURATED_FILE)


def deny():
    raise HTTPException(403, detail={"code": "forbidden", "message": "Not an administrator."})


@pytest.mark.parametrize("path", ["/pleiades/admin/model-lookup?model=qwen3:8b", "/pleiades/admin/curated-models"])
def test_both_routes_are_admin_only(path):
    assert make_app(admin=deny).get(path).status_code == 403
    assert route_class(path.split("?")[0], "GET") == ADMIN  # never served on the client or worker listener

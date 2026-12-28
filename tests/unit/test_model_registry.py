"""RegistryReader (allowlist, limits, cache) and the VRAM estimate, with a mocked HTTP transport."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from server.workers.model_registry import (
    GIB,
    MAX_RESPONSE_BYTES,
    PUBLIC_REGISTRY_HOST,
    MetadataCache,
    OverheadConfig,
    RegistryConfigError,
    RegistryError,
    RegistryMetadata,
    RegistryReader,
    RegistrySettings,
    VramEstimate,
    estimate_vram,
    parse_parameter_size,
    split_reference,
    validate_registry_host,
)

CONFIG_DIGEST = "sha256:" + "a" * 64
MODEL_BYTES = 5_225_374_496


def manifest(model_size=MODEL_BYTES, extra_layers=True):
    layers = [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "b" * 64, "size": model_size}]
    if extra_layers:
        layers += [
            {"mediaType": "application/vnd.ollama.image.template", "digest": "sha256:" + "c" * 64, "size": 1723},
            {"mediaType": "application/vnd.ollama.image.params", "digest": "sha256:" + "d" * 64, "size": 120},
        ]
    return {"schemaVersion": 2, "config": {"digest": CONFIG_DIGEST, "size": 487}, "layers": layers}


CONFIG_BLOB = {"model_format": "gguf", "model_type": "8.2B", "file_type": "Q4_K_M"}


class Registry:
    """Counts requests and answers like the public registry."""

    def __init__(self, handler=None):
        self.requests: list[httpx.Request] = []
        self.handler = handler or self.default

    def default(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/manifests/" in path:
            return httpx.Response(200, json=manifest())
        if "/blobs/" in path:
            return httpx.Response(200, json=CONFIG_BLOB)
        return httpx.Response(404)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self), follow_redirects=False)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def reader_for(registry, *, clock=None, ttl=3600.0, mirror=None, enabled=True):
    return RegistryReader(registry.client(), MetadataCache(ttl, clock=clock or Clock()), mirror=mirror, enabled=enabled)


def lookup(reader, ref="qwen3:8b"):
    return asyncio.run(reader.lookup(ref))


# --- allowed host, manifest and metadata -------------------------------------------------------


def test_reads_manifest_and_config_blob_from_the_public_registry_only():
    registry = Registry()
    meta = lookup(reader_for(registry))
    assert isinstance(meta, RegistryMetadata)
    assert meta.layer_bytes == (MODEL_BYTES,)
    assert meta.download_bytes == MODEL_BYTES + 1723 + 120 + 487
    assert meta.parameter_billions == pytest.approx(8.2) and meta.quantization == "Q4_K_M" and meta.downloadable
    assert {r.url.host for r in registry.requests} == {PUBLIC_REGISTRY_HOST}
    assert registry.requests[0].url.path == "/v2/library/qwen3/manifests/8b"
    assert registry.requests[0].url.scheme == "https"
    assert registry.requests[1].url.path == f"/v2/library/qwen3/blobs/{CONFIG_DIGEST}"


def test_namespace_and_default_tag():
    assert split_reference("qwen3:8b") == ("library", "qwen3", "8b")
    assert split_reference("someone/model") == ("someone", "model", "latest")
    registry = Registry()
    lookup(reader_for(registry), "someone/model")
    assert registry.requests[0].url.path == "/v2/someone/model/manifests/latest"


def test_a_configured_mirror_replaces_the_public_registry():
    registry = Registry()
    reader = reader_for(registry, mirror="Mirror.Internal:5000")
    assert isinstance(lookup(reader), RegistryMetadata)
    assert {r.url.host for r in registry.requests} == {"mirror.internal"}
    assert {r.url.port for r in registry.requests} == {5000}


def test_a_reference_never_chooses_the_host():
    registry = Registry()
    lookup(reader_for(registry), "evil.example.org/model:1")
    assert {r.url.host for r in registry.requests} == {PUBLIC_REGISTRY_HOST}


def test_a_host_outside_the_allowlist_is_refused_before_any_request():
    registry = Registry()
    reader = reader_for(registry)
    reader._allowlist = frozenset()
    result = lookup(reader)
    assert result == RegistryError("registry_unreachable", "host not allowed") and registry.requests == []


@pytest.mark.parametrize("value", ["https://mirror.example", "mirror.example/path", "@mirror.example", "a b", "", "m:99999", "m..x"])
def test_invalid_mirror_values_are_refused(value):
    with pytest.raises(RegistryConfigError):
        validate_registry_host(value)


def test_settings_read_the_environment_and_refuse_a_bad_mirror():
    settings = RegistrySettings.from_env({"PLEIADES_REGISTRY_MIRROR": "mirror.internal:5000", "PLEIADES_REGISTRY_READER": "false"})
    assert settings.mirror == "mirror.internal:5000" and settings.enabled is False and settings.cache_ttl_seconds == 3600.0
    assert RegistrySettings.from_env({}).enabled is True
    with pytest.raises(RegistryConfigError):
        RegistrySettings.from_env({"PLEIADES_REGISTRY_MIRROR": "http://x"})
    with pytest.raises(RegistryConfigError):
        RegistrySettings.from_env({"PLEIADES_REGISTRY_CACHE_TTL_SECONDS": "0"})


# --- redirects of the config blob -------------------------------------------------------------


def storage_redirect(target):
    def handler(request):
        if "/manifests/" in request.url.path:
            return httpx.Response(200, json=manifest())
        if request.url.host == PUBLIC_REGISTRY_HOST:
            return httpx.Response(307, headers={"location": target})
        return httpx.Response(200, json=CONFIG_BLOB)

    return Registry(handler)


def test_the_blob_redirect_to_the_registry_storage_is_followed():
    registry = storage_redirect("https://abc.r2.cloudflarestorage.com/blob?sig=x")
    meta = lookup(reader_for(registry))
    assert isinstance(meta, RegistryMetadata) and meta.quantization == "Q4_K_M"
    assert registry.requests[-1].url.host == "abc.r2.cloudflarestorage.com"


@pytest.mark.parametrize("target", ["https://evil.example.org/blob", "http://abc.r2.cloudflarestorage.com/blob"])
def test_a_redirect_to_another_host_or_to_plain_http_is_refused(target):
    registry = storage_redirect(target)
    result = lookup(reader_for(registry))
    assert isinstance(result, RegistryError) and result.code == "registry_unreachable"
    assert all(r.url.host == PUBLIC_REGISTRY_HOST for r in registry.requests)


def test_a_manifest_redirect_is_refused():
    registry = Registry(lambda r: httpx.Response(307, headers={"location": "https://abc.r2.cloudflarestorage.com/x"}))
    assert lookup(reader_for(registry)).code == "registry_unreachable"


def test_a_mirror_gets_no_storage_redirect_exception():
    def handler(request):
        if "/manifests/" in request.url.path:
            return httpx.Response(200, json=manifest())
        return httpx.Response(307, headers={"location": "https://abc.r2.cloudflarestorage.com/blob"})

    assert lookup(reader_for(Registry(handler), mirror="mirror.internal")).code == "registry_unreachable"


# --- failures ---------------------------------------------------------------------------------


def test_unknown_model_is_not_found():
    result = lookup(reader_for(Registry(lambda r: httpx.Response(404))))
    assert result == RegistryError("model_not_found")


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"), httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow")],
)
def test_tls_failure_and_timeouts_are_registry_unreachable(error):
    def handler(request):
        raise error

    result = lookup(reader_for(Registry(handler)))
    assert isinstance(result, RegistryError) and result.code == "registry_unreachable"
    assert "CERTIFICATE" not in result.detail


def test_a_response_over_one_megabyte_is_refused():
    registry = Registry(lambda r: httpx.Response(200, content=b"{" + b" " * MAX_RESPONSE_BYTES + b"}"))
    result = lookup(reader_for(registry))
    assert isinstance(result, RegistryError) and "1 MB" in result.detail


@pytest.mark.parametrize("status", [401, 429, 500, 503])
def test_other_statuses_are_registry_unreachable(status):
    assert lookup(reader_for(Registry(lambda r: httpx.Response(status)))).code == "registry_unreachable"


def test_a_manifest_that_is_not_json_or_has_no_layers_is_unreachable():
    assert lookup(reader_for(Registry(lambda r: httpx.Response(200, content=b"<html>")))).code == "registry_unreachable"
    assert lookup(reader_for(Registry(lambda r: httpx.Response(200, json={"layers": "x"})))).code == "registry_unreachable"


def test_the_slow_response_is_cut_at_ten_seconds(monkeypatch):
    import server.workers.model_registry as module

    monkeypatch.setattr(module, "REQUEST_TIMEOUT_SECONDS", 0.05)

    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(1)
            return httpx.Response(200, json=manifest())

    reader = RegistryReader(httpx.AsyncClient(transport=Slow()), MetadataCache())
    assert lookup(reader) == RegistryError("registry_unreachable", "timeout")


def test_a_manifest_without_model_layers_is_not_downloadable():
    registry = Registry(lambda r: httpx.Response(200, json=manifest(model_size=0, extra_layers=False)))
    meta = lookup(reader_for(registry), "gpt-oss:120b-cloud")
    assert isinstance(meta, RegistryMetadata) and meta.downloadable is False
    assert len(registry.requests) == 1  # no config blob is read for it


# --- cache ------------------------------------------------------------------------------------


def test_a_valid_cache_entry_answers_without_a_request():
    registry = Registry()
    reader = reader_for(registry)
    first = lookup(reader)
    count = len(registry.requests)
    assert lookup(reader) == first and len(registry.requests) == count


def test_an_expired_entry_is_read_again_and_stale_is_served_while_unreachable():
    clock = Clock()
    state = {"down": False}

    def handler(request):
        if state["down"]:
            raise httpx.ConnectError("down")
        return Registry().default(request)

    registry = Registry(handler)
    reader = reader_for(registry, clock=clock, ttl=60.0)
    first = lookup(reader)
    clock.now += 61
    state["down"] = True
    assert lookup(reader) == first  # stale while unreachable
    state["down"] = False
    before = len(registry.requests)
    assert lookup(reader) == first and len(registry.requests) > before  # read again


def test_not_found_drops_the_cached_entry():
    clock = Clock()
    answers = {"status": 200}

    def handler(request):
        if answers["status"] != 200:
            return httpx.Response(answers["status"])
        return Registry().default(request)

    reader = reader_for(Registry(handler), clock=clock, ttl=60.0)
    assert isinstance(lookup(reader), RegistryMetadata)
    clock.now += 61
    answers["status"] = 404
    assert lookup(reader) == RegistryError("model_not_found")
    answers["status"] = 500
    assert lookup(reader).code == "registry_unreachable"  # nothing stale left to serve


def test_the_cache_is_bounded():
    cache = MetadataCache(60.0, max_entries=3)
    for i in range(10):
        cache.put(("h", f"m{i}"), RegistryMetadata(f"m{i}"))
    assert len(cache) == 3 and cache.get(("h", "m9")) is not None and cache.get(("h", "m0")) is None


# --- disabled by configuration -------------------------------------------------------------------


def test_a_disabled_reader_contacts_no_registry():
    registry = Registry()
    result = lookup(reader_for(registry, enabled=False))
    assert result == RegistryError("registry_disabled") and registry.requests == []


# --- estimate ---------------------------------------------------------------------------------


def test_estimate_of_a_known_model_is_weights_plus_context_and_fixed_overhead():
    meta = RegistryMetadata("qwen3:8b", (MODEL_BYTES,), None, 8.2, "Q4_K_M")
    estimate = estimate_vram(meta, OverheadConfig())
    weights = max(MODEL_BYTES / GIB, 8.2e9 * 4.85 / 8 / GIB)
    assert estimate == VramEstimate(round(weights + 8.2 * 0.0625 + 0.5, 3), "registry")
    # 8.2B at Q4_K_M is about 5.4 GiB: the estimate sits in the usual 6 to 7 GiB range
    assert 5.5 < estimate.gb < 7.5


def test_a_longer_context_needs_more_memory():
    meta = RegistryMetadata("m", (4 * GIB,), None, 7.0, "Q4_K_M")
    short = estimate_vram(meta, OverheadConfig(context_tokens=4096))
    long = estimate_vram(meta, OverheadConfig(context_tokens=32768))
    assert long.gb > short.gb


def test_the_quantization_floor_covers_an_incomplete_layer_list():
    meta = RegistryMetadata("m", (1,), None, 7.0, "F16")
    assert estimate_vram(meta, OverheadConfig(kv_gib_per_billion_params=0, fixed_gib=0)).gb == pytest.approx(7e9 * 2 / GIB, abs=0.001)


@pytest.mark.parametrize("text, expected", [("8.2B", 8.2), ("137M", 0.137), ("1.5T", 1500.0), (" 7b ", 7.0), ("x", None), ("0B", None), (None, None), ("7", None)])
def test_parameter_size_parsing(text, expected):
    assert parse_parameter_size(text) == (pytest.approx(expected) if expected is not None else None)

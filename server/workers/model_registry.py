"""Model registry access of the Gateway: manifest reading, VRAM estimate and the Metadata_Cache.

This module is distinct from ``registry.py`` (worker registration codes).

* ``estimate_vram`` is a pure function of the registry metadata and the overhead setting (Requirement 10.12).
* ``RegistryReader`` reads the manifest and the config blob of a model from the public Ollama registry or from
  the configured Registry_Mirror, never from a host that a request names (Requirements 8.5, 10.5). It verifies
  TLS (the injected ``httpx.AsyncClient`` keeps its default verification), gives each request 10 seconds,
  accepts at most 1 MB per response and keeps results in a TTL cache that is served stale while the registry
  cannot be reached (Requirements 10.6, 10.7, 10.10).

Choices where the specification is silent:

* The public registry answers a request for a small config blob with a redirect to its object storage. The
  reader follows at most 3 redirects, only over HTTPS, only for blob requests, and only to a host that ends in
  one of ``blob_host_suffixes`` (default: the public registry's storage domain). It sends no credential. The
  Registry_Mirror gets no such exception: a mirror must answer from its own host.
* Sizes are in GiB (1024**3 bytes), the unit of the GPU memory figures the workers report.
* The estimate is the larger of the layer total and ``parameters x bits-per-weight`` (a floor for a manifest
  whose layer list is incomplete), plus a context overhead that grows with the parameter count, plus a fixed
  runtime overhead. A quantization missing from the table adds no floor but is still required to be present.
* A manifest with no model layer of positive size is a Cloud_Model: ``RegistryMetadata.downloadable`` is false.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Mapping, Optional, Sequence, Union

import httpx

logger = logging.getLogger(__name__)

GIB = 1024**3

PUBLIC_REGISTRY_HOST = "registry.ollama.ai"
DEFAULT_BLOB_HOST_SUFFIXES = (".r2.cloudflarestorage.com",)
DEFAULT_NAMESPACE = "library"
DEFAULT_TAG = "latest"

REQUEST_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 1_000_000
MAX_REDIRECTS = 3
DEFAULT_CACHE_TTL_SECONDS = 3600.0
MAX_CACHE_ENTRIES = 512

MANIFEST_ACCEPT = "application/vnd.docker.distribution.manifest.v2+json"
MODEL_LAYER_TYPES = (
    "application/vnd.ollama.image.model",
    "application/vnd.ollama.image.projector",
    "application/vnd.ollama.image.adapter",
)

# Error codes of a failed lookup (language-neutral Error_Codes of the design).
MODEL_NOT_FOUND = "model_not_found"
REGISTRY_UNREACHABLE = "registry_unreachable"
REGISTRY_DISABLED = "registry_disabled"

# Bits per weight of the usual GGUF quantizations. Only a floor for the weights size.
BITS_PER_WEIGHT: Mapping[str, float] = {
    "F32": 32.0,
    "F16": 16.0,
    "BF16": 16.0,
    "Q8_0": 8.5,
    "Q6_K": 6.56,
    "Q5_K_M": 5.69,
    "Q5_K_S": 5.54,
    "Q5_0": 5.5,
    "Q4_K_M": 4.85,
    "Q4_K_S": 4.58,
    "Q4_K": 4.7,
    "Q4_0": 4.5,
    "Q4_1": 5.0,
    "Q3_K_M": 3.91,
    "Q3_K_S": 3.5,
    "Q3_K_L": 4.27,
    "Q2_K": 2.96,
    "IQ4_XS": 4.25,
    "IQ4_NL": 4.5,
    "IQ3_XS": 3.3,
    "IQ3_S": 3.44,
    "IQ2_XS": 2.31,
    "IQ2_S": 2.5,
    "MXFP4": 4.25,
}


# --- pure data and estimate ---------------------------------------------------------------


@dataclass(frozen=True)
class RegistryMetadata:
    """What the registry says about one model reference.

    ``layer_bytes`` are the sizes of the layers that hold weights (model, projector, adapter).
    ``download_bytes`` is the size of everything the pull transfers (every layer plus the config blob).
    """

    reference: str
    layer_bytes: tuple[int, ...] = ()
    download_bytes: Optional[int] = None
    parameter_billions: Optional[float] = None
    quantization: Optional[str] = None
    downloadable: bool = True


@dataclass(frozen=True)
class OverheadConfig:
    """Context and runtime overhead added to the weights (Gateway configuration).

    The context overhead is ``kv_gib_per_billion_params`` GiB for each billion parameters at
    ``reference_context_tokens`` and scales linearly with ``context_tokens``.
    """

    context_tokens: int = 4096
    reference_context_tokens: int = 4096
    kv_gib_per_billion_params: float = 0.0625
    fixed_gib: float = 0.5

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "OverheadConfig":
        return cls(
            context_tokens=_env_int(env, "PLEIADES_VRAM_CONTEXT_TOKENS", cls.context_tokens, minimum=1),
            kv_gib_per_billion_params=_env_float(
                env, "PLEIADES_VRAM_KV_GIB_PER_BILLION", cls.kv_gib_per_billion_params, minimum=0.0
            ),
            fixed_gib=_env_float(env, "PLEIADES_VRAM_FIXED_GIB", cls.fixed_gib, minimum=0.0),
        )


@dataclass(frozen=True)
class VramEstimate:
    gb: float
    source: Literal["profile", "registry", "measured", "unknown"]


def estimate_vram(meta: RegistryMetadata, overhead: OverheadConfig) -> Optional[VramEstimate]:
    """VRAM a model needs, from layer sizes, parameter size and quantization plus the overhead.

    Returns ``None`` when a required field is missing: no layer size, no parameter size or no quantization.
    The same inputs always give the same figure, and a larger parameter size never gives a smaller one.
    """
    layers = tuple(meta.layer_bytes)
    params = meta.parameter_billions
    quant = (meta.quantization or "").strip()
    if not layers or any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in layers):
        return None
    if sum(layers) <= 0:
        return None
    if params is None or isinstance(params, bool) or not math.isfinite(params) or params <= 0:
        return None
    if not quant:
        return None
    weights_gib = sum(layers) / GIB
    bpw = BITS_PER_WEIGHT.get(quant.upper())
    if bpw is not None:
        weights_gib = max(weights_gib, params * 1e9 * bpw / 8 / GIB)
    context_scale = overhead.context_tokens / max(1, overhead.reference_context_tokens)
    context_gib = params * overhead.kv_gib_per_billion_params * context_scale
    return VramEstimate(round(weights_gib + context_gib + overhead.fixed_gib, 3), "registry")


_PARAMS = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KMBT])\s*$", re.IGNORECASE)
_PARAM_SCALE = {"K": 1e-6, "M": 1e-3, "B": 1.0, "T": 1e3}


def parse_parameter_size(value: Any) -> Optional[float]:
    """``"8.2B"`` -> ``8.2`` (billions of parameters); ``None`` for anything else."""
    if not isinstance(value, str):
        return None
    match = _PARAMS.match(value)
    if match is None:
        return None
    number = float(match.group(1)) * _PARAM_SCALE[match.group(2).upper()]
    return number if number > 0 and math.isfinite(number) else None


# --- model reference parts and host rules -------------------------------------------------


_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::\d{1,5})?$")


class RegistryConfigError(ValueError):
    """An invalid registry setting. The Gateway refuses to start with it."""


def validate_registry_host(value: str) -> str:
    """A host name with an optional port: no scheme, user information, path, query or whitespace."""
    host = value.strip().lower()
    if not _HOST.match(host) or ".." in host:
        raise RegistryConfigError("the registry mirror must be a host name with an optional port")
    if ":" in host and not 1 <= int(host.rsplit(":", 1)[1]) <= 65535:
        raise RegistryConfigError("the registry mirror port must be between 1 and 65535")
    return host


def split_reference(reference: str) -> tuple[str, str, str]:
    """``(namespace, name, tag)`` of a Model_Reference already checked against the Reference_Format."""
    path, _, tag = reference.partition(":")
    parts = path.split("/")
    if len(parts) == 2:
        return parts[0], parts[1], tag or DEFAULT_TAG
    return DEFAULT_NAMESPACE, parts[0], tag or DEFAULT_TAG


@dataclass(frozen=True)
class RegistryError:
    """A failed lookup. ``code`` is ``model_not_found``, ``registry_unreachable`` or ``registry_disabled``."""

    code: str
    detail: str = ""


# --- settings -----------------------------------------------------------------------------


def _env_int(env: Mapping[str, str], name: str, default: int, *, minimum: int) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise RegistryConfigError(f"{name} must be an integer") from exc
    if value < minimum:
        raise RegistryConfigError(f"{name} must be at least {minimum}")
    return value


def _env_float(env: Mapping[str, str], name: str, default: float, *, minimum: float) -> float:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise RegistryConfigError(f"{name} must be a number") from exc
    if not math.isfinite(value) or value < minimum:
        raise RegistryConfigError(f"{name} must be a number of at least {minimum:g}")
    return value


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = (env.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw not in ("0", "false", "no", "off")


@dataclass(frozen=True)
class RegistrySettings:
    """Gateway settings of the Registry_Reader (Requirements 8.3, 10.2, 10.7, 10.8)."""

    enabled: bool = True
    mirror: Optional[str] = None
    cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS
    overhead: OverheadConfig = field(default_factory=OverheadConfig)

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "RegistrySettings":
        import os  # noqa: PLC0415

        env = os.environ if env is None else env
        mirror = (env.get("PLEIADES_REGISTRY_MIRROR") or "").strip()
        return cls(
            enabled=_env_bool(env, "PLEIADES_REGISTRY_READER", True),
            mirror=validate_registry_host(mirror) if mirror else None,
            cache_ttl_seconds=_env_float(env, "PLEIADES_REGISTRY_CACHE_TTL_SECONDS", DEFAULT_CACHE_TTL_SECONDS, minimum=1.0),
            overhead=OverheadConfig.from_env(env),
        )


# --- cache --------------------------------------------------------------------------------


@dataclass
class _Entry:
    value: RegistryMetadata
    stored_at: float


class MetadataCache:
    """In-memory TTL cache keyed by ``(host, reference)``. ``clock`` is injectable for tests."""

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        *,
        max_entries: int = MAX_CACHE_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._clock = clock
        self._entries: dict[tuple[str, str], _Entry] = {}

    def get(self, key: tuple[str, str]) -> Optional[RegistryMetadata]:
        """The entry while it is valid (younger than the TTL)."""
        entry = self._entries.get(key)
        if entry is None or self._clock() - entry.stored_at >= self._ttl:
            return None
        return entry.value

    def get_stale(self, key: tuple[str, str]) -> Optional[RegistryMetadata]:
        """The entry whatever its age, for the stale-while-unreachable rule."""
        entry = self._entries.get(key)
        return None if entry is None else entry.value

    def put(self, key: tuple[str, str], value: RegistryMetadata) -> None:
        self._entries.pop(key, None)
        while len(self._entries) >= self._max:
            self._entries.pop(next(iter(self._entries)))
        self._entries[key] = _Entry(value, self._clock())

    def discard(self, key: tuple[str, str]) -> None:
        self._entries.pop(key, None)

    def __len__(self) -> int:
        return len(self._entries)


# --- reader -------------------------------------------------------------------------------


def build_registry_http_client() -> httpx.AsyncClient:
    """HTTP client of the reader: TLS verified, 10 s timeout, no automatic redirect."""
    return httpx.AsyncClient(
        verify=True,
        follow_redirects=False,
        timeout=httpx.Timeout(REQUEST_TIMEOUT_SECONDS),
        headers={"User-Agent": "pleiades-gateway"},
    )


class _Unreachable(Exception):
    pass


class _NotFound(Exception):
    pass


class RegistryReader:
    """Reads model metadata from the public registry or the Registry_Mirror (never from a request host).

    ``http`` is an ``httpx.AsyncClient`` (tests pass one with a ``MockTransport``); without it one is built
    on first use. ``allowlist`` is the set of hosts the reader may contact; the host it uses is the mirror
    when one is configured, else the public registry, and it is refused when it is not in the allowlist.
    """

    def __init__(
        self,
        http: Optional[httpx.AsyncClient] = None,
        cache: Optional[MetadataCache] = None,
        allowlist: Optional[Sequence[str]] = None,
        mirror: Optional[str] = None,
        *,
        enabled: bool = True,
        blob_host_suffixes: Sequence[str] = DEFAULT_BLOB_HOST_SUFFIXES,
    ) -> None:
        self._http = http
        self._cache = cache if cache is not None else MetadataCache()
        self._mirror = validate_registry_host(mirror) if mirror else None
        hosts = {PUBLIC_REGISTRY_HOST}
        if self._mirror:
            hosts.add(self._mirror)
        hosts.update(h.strip().lower() for h in (allowlist or ()) if h.strip())
        self._allowlist = frozenset(hosts)
        self._enabled = enabled
        # A mirror answers from its own host: the storage redirect exception is for the public registry only.
        self._blob_suffixes = () if self._mirror else tuple(s.lower() for s in blob_host_suffixes)

    @classmethod
    def from_settings(cls, settings: RegistrySettings, http: Optional[httpx.AsyncClient] = None) -> "RegistryReader":
        return cls(
            http,
            MetadataCache(settings.cache_ttl_seconds),
            mirror=settings.mirror,
            enabled=settings.enabled,
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def host(self) -> str:
        return self._mirror or PUBLIC_REGISTRY_HOST

    @property
    def mirror(self) -> Optional[str]:
        return self._mirror

    async def lookup(self, reference: str) -> Union[RegistryMetadata, RegistryError]:
        """Metadata of ``reference`` (a Model_Reference that passed the Reference_Format)."""
        if not self._enabled:
            return RegistryError(REGISTRY_DISABLED)
        host = self.host
        if host not in self._allowlist:
            return RegistryError(REGISTRY_UNREACHABLE, "host not allowed")
        namespace, name, tag = split_reference(reference)
        key = (host, f"{namespace}/{name}:{tag}")
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        try:
            meta = await self._fetch(host, reference, namespace, name, tag)
        except _NotFound:
            self._cache.discard(key)
            return RegistryError(MODEL_NOT_FOUND)
        except _Unreachable as error:
            stale = self._cache.get_stale(key)
            if stale is not None:
                return stale
            return RegistryError(REGISTRY_UNREACHABLE, str(error))
        self._cache.put(key, meta)
        return meta

    # -- network -----------------------------------------------------------------------

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = build_registry_http_client()
        return self._http

    async def _fetch(self, host: str, reference: str, namespace: str, name: str, tag: str) -> RegistryMetadata:
        base = f"https://{host}/v2/{namespace}/{name}"
        manifest = await self._get_json(f"{base}/manifests/{tag}", MANIFEST_ACCEPT, host, blob=False)
        if not isinstance(manifest, dict):
            raise _Unreachable("manifest is not an object")
        layers = manifest.get("layers")
        if not isinstance(layers, list):
            raise _Unreachable("manifest has no layer list")
        weights: list[int] = []
        total = 0
        for layer in layers:
            size = layer.get("size") if isinstance(layer, dict) else None
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise _Unreachable("manifest layer without a valid size")
            total += size
            if layer.get("mediaType") in MODEL_LAYER_TYPES:
                weights.append(size)
        config = manifest.get("config")
        config_size = config.get("size") if isinstance(config, dict) else None
        if isinstance(config_size, int) and not isinstance(config_size, bool) and config_size >= 0:
            total += config_size
        downloadable = any(size > 0 for size in weights)
        params: Optional[float] = None
        quant: Optional[str] = None
        digest = config.get("digest") if isinstance(config, dict) else None
        if downloadable and isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            blob = await self._get_json(f"{base}/blobs/{digest}", "application/json", host, blob=True)
            if isinstance(blob, dict):
                params = parse_parameter_size(blob.get("model_type"))
                file_type = blob.get("file_type")
                quant = file_type.strip() if isinstance(file_type, str) and file_type.strip() else None
        return RegistryMetadata(
            reference=reference,
            layer_bytes=tuple(weights),
            download_bytes=total,
            parameter_billions=params,
            quantization=quant,
            downloadable=downloadable,
        )

    def _redirect_allowed(self, url: httpx.URL, host: str) -> bool:
        target = url.host.lower()
        if url.scheme != "https":
            return False
        return target == host.split(":")[0] or any(target.endswith(s) for s in self._blob_suffixes)

    async def _get_json(self, url: str, accept: str, host: str, *, blob: bool) -> Any:
        try:
            return await asyncio.wait_for(self._get_json_once(url, accept, host, blob), REQUEST_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            raise _Unreachable("timeout") from None

    async def _get_json_once(self, url: str, accept: str, host: str, blob: bool) -> Any:
        client = await self._client()
        current = url
        for hop in range(MAX_REDIRECTS + 1):
            try:
                async with client.stream("GET", current, headers={"Accept": accept}) as response:
                    status = response.status_code
                    if status in (301, 302, 303, 307, 308):
                        if not blob or hop == MAX_REDIRECTS:
                            raise _Unreachable("redirect refused")
                        location = response.headers.get("location")
                        if not location:
                            raise _Unreachable("redirect without a location")
                        target = httpx.URL(current).join(location)
                        if not self._redirect_allowed(target, host):
                            raise _Unreachable("redirect to a host that is not allowed")
                        current = str(target)
                        continue
                    if status == 404:
                        raise _NotFound()
                    if status != 200:
                        raise _Unreachable(f"registry answered {status}")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE_BYTES:
                            raise _Unreachable("response larger than 1 MB")
            except httpx.TimeoutException:
                raise _Unreachable("timeout") from None
            except httpx.HTTPError as error:
                # Only the exception type is kept: its text may carry a URL with a signature.
                raise _Unreachable(type(error).__name__) from None
            try:
                return json.loads(bytes(body))
            except ValueError:
                raise _Unreachable("response is not JSON") from None
        raise _Unreachable("too many redirects")

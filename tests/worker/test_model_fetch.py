"""Model download of a GGUF file from Hugging Face: resume, hash check, HTTPS-only redirects, storage reserve, atomic
install, removal, and the load plan. A fake file server (``httpx.MockTransport``) stands in for the network."""
import asyncio
import hashlib
import struct

import httpx
import pytest

from runtimes.gguf_meta import GgufError, read_gguf_file
from runtimes.llamacpp_plan import FIXED_OVERHEAD_BYTES, PlanError, build_load_plan, context_candidates
from runtimes.model_fetch import (
    HASH_MISMATCH,
    INSUFFICIENT_DISK,
    REDIRECT_NOT_HTTPS,
    DISK_UNKNOWN,
    FetchError,
    HfArtifact,
    ModelFetcher,
    installed_models,
    remove_reference,
)

REV = "a" * 40
REFERENCE = "hf.co/acme/tiny-gguf:Q4_K_M"
DATA = bytes(range(256)) * 40  # 10 240 bytes
SHA = hashlib.sha256(DATA).hexdigest()


def artifact(data=DATA, sha=None):
    return HfArtifact("acme", "tiny-gguf", REV, "tiny-Q4_K_M.gguf", sha or hashlib.sha256(data).hexdigest(), len(data))


class _Cut(httpx.AsyncByteStream):
    """A streamed body in pieces of 1000 bytes. With ``cut`` set it ends with a connection error after that many bytes."""

    def __init__(self, body: bytes, cut: int | None = None) -> None:
        self.body, self.cut = body, cut

    async def __aiter__(self):
        end = len(self.body) if self.cut is None else self.cut
        for start in range(0, end, 1000):
            yield self.body[start : min(start + 1000, end)]
        if self.cut is not None:
            raise httpx.ReadError("connection lost")


class FakeHf:
    """huggingface.co answers with a redirect to a CDN host, which serves the bytes and honors ``Range``."""

    def __init__(self, data=DATA, redirect_to="https://cdn.example.org/blob", ignore_range=False):
        self.data, self.redirect_to, self.ignore_range = data, redirect_to, ignore_range
        self.cut_at: int | None = None  # cut the next body after this many bytes
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host == "huggingface.co":
            return httpx.Response(302, headers={"location": self.redirect_to})
        start = 0
        header = request.headers.get("range")
        if header and not self.ignore_range:
            start = int(header.removeprefix("bytes=").rstrip("-"))
            if start >= len(self.data):
                return httpx.Response(416)
        body = self.data[start:]
        headers = {"content-length": str(len(body))}
        status = 200
        if start:
            status = 206
            headers["content-range"] = f"bytes {start}-{len(self.data) - 1}/{len(self.data)}"
        cut, self.cut_at = self.cut_at, None
        return httpx.Response(status, headers=headers, stream=_Cut(body, cut))

    def client(self, _stall):
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler), follow_redirects=False)


def fetcher(tmp_path, fake, free=10**12, floor=0, token=None):
    return ModelFetcher(
        tmp_path / "models", client=fake.client, disk_free=lambda _folder: free, disk_floor_bytes=floor,
        token=lambda: token,
    )


def run(coro):
    return asyncio.run(coro)


def test_download_verifies_the_hash_and_installs_atomically(tmp_path):
    fake, seen = FakeHf(), []
    f = fetcher(tmp_path, fake)
    art = artifact()
    final = art.path(f.models_dir)

    def progress(done, total):
        seen.append((done, total, final.exists()))

    path = run(f.fetch(art, REFERENCE, progress))
    assert path == final == tmp_path / "models" / "acme__tiny-gguf" / REV / "tiny-Q4_K_M.gguf"
    assert final.read_bytes() == DATA and not final.with_name(final.name + ".part").exists()
    assert seen and seen[-1][:2] == (len(DATA), len(DATA))
    assert not any(exists for *_, exists in seen)  # the final name appears only after the check
    assert [(i.reference, i.size) for i in installed_models(f.models_dir)] == [(REFERENCE, len(DATA))]
    assert f.is_installed(art)


def test_an_interrupted_download_resumes_with_a_range_request(tmp_path):
    fake = FakeHf()
    f = fetcher(tmp_path, fake)
    art = artifact()
    fake.cut_at = 3000
    with pytest.raises(FetchError) as caught:
        run(f.fetch(art, REFERENCE))
    assert caught.value.code == "download_incomplete"
    part = art.path(f.models_dir).with_name("tiny-Q4_K_M.gguf.part")
    assert part.stat().st_size == 3000 and not art.path(f.models_dir).exists()
    run(f.fetch(art, REFERENCE))
    ranged = [r for r in fake.requests if r.headers.get("range")]
    assert ranged and ranged[-1].headers["range"] == "bytes=3000-"
    assert art.path(f.models_dir).read_bytes() == DATA


def test_a_server_that_ignores_range_restarts_the_download(tmp_path):
    fake = FakeHf(ignore_range=True)
    f = fetcher(tmp_path, fake)
    art = artifact()
    fake.cut_at = 1000
    with pytest.raises(FetchError):
        run(f.fetch(art, REFERENCE))
    run(f.fetch(art, REFERENCE))
    assert art.path(f.models_dir).read_bytes() == DATA


def test_a_hash_mismatch_deletes_the_part_file_and_installs_nothing(tmp_path):
    fake = FakeHf(data=DATA[:-1] + b"\x00")  # same size, other content
    f = fetcher(tmp_path, fake)
    art = artifact(sha=SHA)
    with pytest.raises(FetchError) as caught:
        run(f.fetch(art, REFERENCE))
    assert caught.value.code == HASH_MISMATCH
    folder = art.directory(f.models_dir)
    assert list(folder.iterdir()) == [] and installed_models(f.models_dir) == []


def test_a_redirect_to_a_non_https_address_is_refused(tmp_path):
    fake = FakeHf(redirect_to="http://cdn.example.org/blob")
    f = fetcher(tmp_path, fake)
    with pytest.raises(FetchError) as caught:
        run(f.fetch(artifact(), REFERENCE))
    assert caught.value.code == REDIRECT_NOT_HTTPS
    assert all(r.url.host == "huggingface.co" for r in fake.requests)  # the plain-http address was never requested


def test_the_token_goes_to_hugging_face_only_not_to_the_redirect_target(tmp_path):
    fake = FakeHf()
    run(fetcher(tmp_path, fake, token="hf_secret_value").fetch(artifact(), REFERENCE))
    by_host = {r.url.host: r.headers.get("authorization") for r in fake.requests}
    assert by_host == {"huggingface.co": "Bearer hf_secret_value", "cdn.example.org": None}


def test_the_storage_reserve_is_checked_before_any_request(tmp_path):
    fake = FakeHf()
    art = artifact()
    with pytest.raises(FetchError) as caught:
        run(fetcher(tmp_path, fake, free=len(DATA) + 99, floor=100).fetch(art, REFERENCE))  # bytes left + reserve > free
    assert caught.value.code == INSUFFICIENT_DISK and fake.requests == []
    unknown = ModelFetcher(tmp_path / "models", client=fake.client, disk_free=lambda _f: None)
    with pytest.raises(FetchError) as caught:
        run(unknown.fetch(art, REFERENCE))
    assert caught.value.code == DISK_UNKNOWN and fake.requests == []
    run(fetcher(tmp_path, fake, free=len(DATA) + 100, floor=100).fetch(art, REFERENCE))  # exactly enough


def test_removal_deletes_the_files_and_the_empty_folders(tmp_path):
    fake = FakeHf()
    f = fetcher(tmp_path, fake)
    art = artifact()
    run(f.fetch(art, REFERENCE))
    assert remove_reference(f.models_dir, REFERENCE) == 2  # the file and its record
    assert installed_models(f.models_dir) == [] and list(f.models_dir.iterdir()) == []
    assert remove_reference(f.models_dir, REFERENCE) == 0


@pytest.mark.parametrize(
    "change",
    [{"file": "../evil.gguf"}, {"file": "a/../b.gguf"}, {"file": "model.bin"}, {"revision": "main"}, {"sha256": "zz"}, {"size": 0}, {"owner": "a/b"}],
)
def test_an_artifact_with_an_unsafe_field_is_refused(change):
    good = {"owner": "acme", "repo": "r", "revision": REV, "file": "m.gguf", "sha256": SHA, "size": 5}
    assert HfArtifact.from_wire(good).file == "m.gguf"
    with pytest.raises(FetchError):
        HfArtifact.from_wire({**good, **change})


# --- GGUF header and load plan -------------------------------------------------------------------


def _string(text: str) -> bytes:
    raw = text.encode()
    return struct.pack("<Q", len(raw)) + raw


def write_gguf(path, *, layers=32, embd=4096, heads=32, kv_heads=8, context=8192, payload=1 << 20):
    def kv_u32(key, value):
        return _string(key) + struct.pack("<II", 4, value)

    items = [
        _string("general.architecture") + struct.pack("<I", 8) + _string("llama"),
        kv_u32("llama.block_count", layers), kv_u32("llama.embedding_length", embd),
        kv_u32("llama.attention.head_count", heads), kv_u32("llama.attention.head_count_kv", kv_heads),
        kv_u32("llama.context_length", context),
        _string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 3) + b"".join(_string(t) for t in ("a", "bb", "ccc")),
        _string("tokenizer.ggml.scores") + struct.pack("<IIQ", 9, 6, 3) + struct.pack("<3f", 0.1, 0.2, 0.3),
    ]
    body = b"GGUF" + struct.pack("<IQQ", 3, 0, len(items)) + b"".join(items)
    path.write_bytes(body + b"\x00" * payload)
    return path


def test_the_gguf_header_gives_the_model_shape(tmp_path):
    info = read_gguf_file(str(write_gguf(tmp_path / "m.gguf")))
    assert (info.n_layers, info.n_embd, info.n_head_kv, info.context_length) == (32, 4096, 8, 8192)
    assert info.kv_bytes_per_token() == 32 * 8 * (128 + 128) * 2
    (tmp_path / "junk.gguf").write_bytes(b"not a model")
    with pytest.raises(GgufError):
        read_gguf_file(str(tmp_path / "junk.gguf"))


def test_the_load_plan_picks_the_largest_context_that_fits(tmp_path):
    model = write_gguf(tmp_path / "m.gguf")
    weights = model.stat().st_size
    overhead = FIXED_OVERHEAD_BYTES + int(weights * 0.03)
    kv = 32 * 8 * 256 * 2  # bytes per token
    budget = weights + overhead + kv * 5000  # room for 5000 tokens in total
    planned = build_load_plan(str(model), budget_bytes=budget, slots=1, ceiling=131072, min_context=1024)
    assert planned.from_header and (planned.plan.context, planned.plan.parallel) == (4096, 1)
    assert planned.plan.model_path == str(model)
    # The Gateway ceiling caps the context even when more fits.
    capped = build_load_plan(str(model), budget_bytes=budget * 100, slots=1, ceiling=2048, min_context=1024)
    assert capped.plan.context == 2048
    # The model's own context length caps it as well.
    assert build_load_plan(str(model), budget_bytes=budget * 100, slots=1, ceiling=10**6, min_context=1024).plan.context == 8192


def test_the_slots_share_the_total_context(tmp_path):
    model = write_gguf(tmp_path / "m.gguf")
    weights = model.stat().st_size
    budget = weights + FIXED_OVERHEAD_BYTES + int(weights * 0.03) + 32 * 8 * 256 * 2 * 10000
    planned = build_load_plan(str(model), budget_bytes=budget, slots=2, ceiling=131072, min_context=1024)
    assert planned.plan.parallel == 2 and planned.plan.context == planned.per_slot_context * 2
    assert planned.per_slot_context == 4096  # 2 x 4096 = 8192 tokens fit in 10000, 2 x 8192 does not


def test_a_model_that_does_not_fit_fails_with_insufficient_vram(tmp_path):
    model = write_gguf(tmp_path / "m.gguf")
    with pytest.raises(PlanError) as caught:
        build_load_plan(str(model), budget_bytes=model.stat().st_size, slots=1)
    assert caught.value.code == "insufficient_vram"


def test_without_a_readable_header_the_file_size_gives_a_documented_estimate(tmp_path):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"\x01" * (8 << 20))
    planned = build_load_plan(str(model), budget_bytes=4 << 30, slots=1, ceiling=4096, min_context=512)
    assert not planned.from_header and planned.plan.context == 4096
    assert planned.figures.kv_per_token == (8 << 20) // 4096


def test_context_candidates_halve_down_to_the_floor():
    assert context_candidates(32768, 131072, 4096) == [32768, 16384, 8192, 4096]
    assert context_candidates(None, 16384, 4096) == [16384, 8192, 4096]
    assert context_candidates(1024, 131072, 4096) == [1024]

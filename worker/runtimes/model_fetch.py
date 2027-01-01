"""Download of a GGUF model from Hugging Face, done by the Worker and checked before use.

llama.cpp's own ``-hf`` download is not used. The Gateway resolves the approved revision (a commit id) and the
SHA-256 and size Hugging Face publishes for the file, and sends them with the push or the allocation. The Worker:

* downloads ``https://huggingface.co/<owner>/<repo>/resolve/<revision>/<file>`` over verified TLS. A redirect is
  followed only to ``https`` (Hugging Face sends the file to its CDN). The token of a gated repository goes to the
  first host only, never to a redirect target, and is never logged;
* resumes with an HTTP ``Range`` request into ``<file>.part``: the bytes already on disk are hashed again first;
* checks the free disk before it starts (the bytes left to download plus the reserve);
* hashes the stream, checks the size, and renames the part file to its final name only when the SHA-256 matches.
  On a mismatch the part file is deleted;
* keeps one folder per revision: ``<models>/<owner>__<repo>/<revision>/<file>``, with a small
  ``<file>.pleiades.json`` that records the reference the file was installed for.

Network, clock and disk figures are injected, so tests run with a fake file server.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Optional
from urllib.parse import urljoin, urlsplit

import httpx

logger = logging.getLogger(__name__)

HF_BASE_URL = "https://huggingface.co"
CHUNK_BYTES = 1024 * 1024
DISK_CHECK_BYTES = 64 * CHUNK_BYTES
MAX_REDIRECTS = 5
STALL_SECONDS = 5 * 60.0
DEFAULT_DISK_FLOOR_BYTES = 1024**3  # the same floor the Ollama push keeps
SIDECAR_SUFFIX = ".pleiades.json"
PART_SUFFIX = ".part"

# Codes (language-neutral). The disk and stall codes are the ones of the Ollama push flow.
INVALID_ARTIFACT = "invalid_artifact"
INSUFFICIENT_DISK = "insufficient_disk"
DISK_UNKNOWN = "disk_unknown"
STALLED = "stalled"
REDIRECT_NOT_HTTPS = "redirect_not_https"
TOO_MANY_REDIRECTS = "too_many_redirects"
HASH_MISMATCH = "hash_mismatch"
SIZE_MISMATCH = "size_mismatch"
DOWNLOAD_INCOMPLETE = "download_incomplete"
DOWNLOAD_FAILED = "download_failed"
AUTH_REQUIRED = "hf_auth_required"
NOT_FOUND = "model_not_found"

_OWNER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
_REVISION = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+=-]{0,199}$")
_CONTENT_RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+|\*)$")

Progress = Callable[[int, int], None]
ClientFactory = Callable[[float], httpx.AsyncClient]
DiskFree = Callable[[Path], Optional[int]]


class FetchError(Exception):
    """The download failed. ``code`` is safe to log and to send to the Gateway."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class HfArtifact:
    """One GGUF file of one Hugging Face revision, with the figures the Gateway resolved. The Worker never computes them."""

    owner: str
    repo: str
    revision: str
    file: str
    sha256: str
    size: int

    @classmethod
    def from_wire(cls, raw: Any) -> "HfArtifact":
        """Validate the ``artifact`` object of a push or an allocation. Raises ``FetchError(invalid_artifact)``."""
        if not isinstance(raw, Mapping):
            raise FetchError(INVALID_ARTIFACT)
        owner, repo, revision = raw.get("owner"), raw.get("repo"), raw.get("revision")
        file, sha256, size = raw.get("file"), raw.get("sha256"), raw.get("size")
        ok = (
            isinstance(owner, str) and _OWNER.match(owner) and isinstance(repo, str) and _OWNER.match(repo)
            and isinstance(revision, str) and _REVISION.match(revision)
            and isinstance(sha256, str) and _SHA256.match(sha256.lower())
            and isinstance(size, int) and not isinstance(size, bool) and size > 0
            and isinstance(file, str) and _valid_file(file)
        )
        if not ok:
            raise FetchError(INVALID_ARTIFACT)
        return cls(owner, repo, revision, file, sha256.lower(), size)  # type: ignore[arg-type]

    def url(self, base: str = HF_BASE_URL) -> str:
        from urllib.parse import quote

        return f"{base.rstrip('/')}/{self.owner}/{self.repo}/resolve/{self.revision}/{quote(self.file, safe='/')}"

    def directory(self, models_dir: Path) -> Path:
        return Path(models_dir) / f"{self.owner}__{self.repo}" / self.revision

    def path(self, models_dir: Path) -> Path:
        return self.directory(models_dir).joinpath(*self.file.split("/"))


def _valid_file(name: str) -> bool:
    parts = name.split("/")
    return (
        name.lower().endswith(".gguf") and len(name) <= 300 and len(parts) <= 4
        and all(_SEGMENT.match(p) and p not in (".", "..") for p in parts)
    )


def check_storage(remaining: int, free: Optional[int], floor: int) -> None:
    """The storage reserve rule of the push flow: the bytes left plus the reserve must fit in the free disk."""
    if free is None:
        raise FetchError(DISK_UNKNOWN)
    if remaining + floor > free:
        raise FetchError(INSUFFICIENT_DISK)


def default_client(stall_seconds: float) -> httpx.AsyncClient:
    """Verified TLS (the default), no proxy from the environment, no automatic redirects."""
    return httpx.AsyncClient(
        trust_env=False, follow_redirects=False, verify=True,
        timeout=httpx.Timeout(stall_seconds, connect=15.0),
    )


def _hash_file(path: Path, digest: Any) -> int:
    done = 0
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK_BYTES)
            if not block:
                return done
            digest.update(block)
            done += len(block)


def _disk_free_default(folder: Path) -> Optional[int]:
    from cli.system_info import disk_free_bytes  # noqa: PLC0415 - late: keeps the runtime package free of cli imports

    return disk_free_bytes(folder)


class ModelFetcher:
    """Downloads and verifies one GGUF artifact into the models folder."""

    def __init__(
        self,
        models_dir: Path,
        *,
        token: Callable[[], Optional[str]] = lambda: None,
        client: ClientFactory = default_client,
        disk_free: DiskFree = _disk_free_default,
        disk_floor_bytes: int = DEFAULT_DISK_FLOOR_BYTES,
        base_url: str = HF_BASE_URL,
        stall_seconds: float = STALL_SECONDS,
    ) -> None:
        self.models_dir = Path(models_dir)
        self._token, self._client = token, client
        self._disk_free, self._floor = disk_free, disk_floor_bytes
        self._base = base_url
        self._stall = stall_seconds

    # -- queries -----------------------------------------------------------------------
    def is_installed(self, artifact: HfArtifact) -> bool:
        path = artifact.path(self.models_dir)
        try:
            return path.is_file() and path.stat().st_size == artifact.size
        except OSError:
            return False

    # -- download ----------------------------------------------------------------------
    async def fetch(self, artifact: HfArtifact, reference: str, progress: Optional[Progress] = None) -> Path:
        """Make ``artifact`` available and return its path. Raises ``FetchError``. Cancelling keeps the part file for the resume."""
        final = artifact.path(self.models_dir)
        if self.is_installed(artifact):
            await asyncio.to_thread(_write_sidecar, final, reference, artifact)
            return final
        final.parent.mkdir(parents=True, exist_ok=True)
        part = final.with_name(final.name + PART_SUFFIX)
        digest = hashlib.sha256()
        have = 0
        if part.is_file():
            if part.stat().st_size > artifact.size:
                part.unlink()
            else:
                have = await asyncio.to_thread(_hash_file, part, digest)
        self._check_disk(artifact.size - have, final.parent)
        logger.info("model download: %s/%s at %s (%d of %d bytes on disk)", artifact.owner, artifact.repo, artifact.revision[:12], have, artifact.size)
        have, digest = await self._download(artifact, part, have, digest, progress)
        if have != artifact.size:
            raise FetchError(DOWNLOAD_INCOMPLETE)  # the part file stays: the next try resumes
        if not hmac.compare_digest(digest.hexdigest(), artifact.sha256):
            _unlink(part)
            raise FetchError(HASH_MISMATCH)
        with open(part, "rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(part, final)  # atomic: the final name exists only for a verified file
        await asyncio.to_thread(_write_sidecar, final, reference, artifact)
        return final

    def _check_disk(self, remaining: int, folder: Path) -> None:
        check_storage(max(0, remaining), self._disk_free(folder), self._floor)

    async def _download(self, artifact: HfArtifact, part: Path, have: int, digest: Any, progress: Optional[Progress]):
        retried = False
        while True:
            try:
                return await self._stream(artifact, part, have, digest, progress)
            except _RestartDownload:
                if retried:
                    raise FetchError(DOWNLOAD_FAILED) from None
                retried = True  # the server refused the range or ignored it: start over once
                _unlink(part)
                have, digest = 0, hashlib.sha256()

    async def _stream(self, artifact: HfArtifact, part: Path, have: int, digest: Any, progress: Optional[Progress]):
        headers = {"Accept-Encoding": "identity"}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            async with self._client(self._stall) as client:
                async with self._open(client, artifact.url(self._base), headers) as res:
                    if res.status_code == 416:
                        if have == artifact.size:
                            return have, digest
                        raise _RestartDownload()
                    if res.status_code in (401, 403):
                        raise FetchError(AUTH_REQUIRED)
                    if res.status_code == 404:
                        raise FetchError(NOT_FOUND)
                    if res.status_code >= 400:
                        raise FetchError(f"download_http_{res.status_code}")
                    mode = "ab"
                    if have:
                        if res.status_code != 206 or not _range_starts_at(res.headers.get("content-range"), have):
                            raise _RestartDownload()  # a 200 sends the whole file: the part file cannot be used
                    elif res.status_code == 206:
                        raise FetchError(DOWNLOAD_FAILED)
                    else:
                        mode = "wb"
                    checked = 0
                    with open(part, mode) as out:
                        async for block in res.aiter_raw():  # as the network delivers: a dropped connection loses no received bytes
                            if have + len(block) > artifact.size:
                                raise FetchError(SIZE_MISMATCH)
                            out.write(block)
                            digest.update(block)
                            have += len(block)
                            if progress is not None:
                                progress(have, artifact.size)
                            checked += len(block)
                            if checked >= DISK_CHECK_BYTES:  # the disk is read again now and then, as the Ollama push does
                                checked = 0
                                self._check_disk(artifact.size - have, part.parent)
        except httpx.TimeoutException:
            raise FetchError(STALLED) from None
        except httpx.TransportError:
            raise FetchError(DOWNLOAD_INCOMPLETE) from None
        return have, digest

    def _open(self, client: httpx.AsyncClient, url: str, headers: dict[str, str]):
        return _Redirected(client, url, headers, self._token())


class _RestartDownload(Exception):
    pass


class _Redirected:
    """``client.stream`` that follows redirects by hand: ``https`` only, and the token goes to the first host only."""

    def __init__(self, client: httpx.AsyncClient, url: str, headers: dict[str, str], token: Optional[str]) -> None:
        self._client, self._url, self._headers, self._token = client, url, headers, token
        self._cm: Any = None

    async def __aenter__(self) -> httpx.Response:
        url, first_host = self._url, urlsplit(self._url).hostname
        if urlsplit(url).scheme != "https":
            raise FetchError(REDIRECT_NOT_HTTPS)
        for _ in range(MAX_REDIRECTS + 1):
            headers = dict(self._headers)
            if self._token and urlsplit(url).hostname == first_host:
                headers["Authorization"] = f"Bearer {self._token}"
            self._cm = self._client.stream("GET", url, headers=headers)
            res = await self._cm.__aenter__()
            if res.status_code not in (301, 302, 303, 307, 308):
                return res
            location = res.headers.get("location")
            await self._cm.__aexit__(None, None, None)
            self._cm = None
            if not location:
                raise FetchError(DOWNLOAD_FAILED)
            url = urljoin(url, location)
            if urlsplit(url).scheme != "https":
                raise FetchError(REDIRECT_NOT_HTTPS)
        raise FetchError(TOO_MANY_REDIRECTS)

    async def __aexit__(self, *exc: Any) -> None:
        if self._cm is not None:
            await self._cm.__aexit__(*exc)


def _range_starts_at(header: Optional[str], start: int) -> bool:
    match = _CONTENT_RANGE.match(header or "")
    return match is not None and int(match.group(1)) == start


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _write_sidecar(final: Path, reference: str, artifact: HfArtifact) -> None:
    """Record which reference the file serves. Written after the rename, through a temporary file."""
    body = {
        "reference": reference, "owner": artifact.owner, "repo": artifact.repo, "revision": artifact.revision,
        "file": artifact.file, "sha256": artifact.sha256, "size": artifact.size,
    }
    target = final.with_name(final.name + SIDECAR_SUFFIX)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, target)


# -- installed models --------------------------------------------------------------------


@dataclass(frozen=True)
class InstalledModel:
    reference: str
    path: Path
    size: int
    revision: str


def installed_models(models_dir: Path) -> list[InstalledModel]:
    """The GGUF files this module installed (those with a sidecar and a file of the recorded size). Newest first per reference."""
    found: dict[str, tuple[float, InstalledModel]] = {}
    root = Path(models_dir)
    if not root.is_dir():
        return []
    for sidecar in root.rglob("*" + SIDECAR_SUFFIX):
        try:
            body = json.loads(sidecar.read_text(encoding="utf-8"))
            path = sidecar.with_name(sidecar.name[: -len(SIDECAR_SUFFIX)])
            size = path.stat().st_size
            mtime = sidecar.stat().st_mtime
        except (OSError, ValueError):
            continue
        reference = body.get("reference") if isinstance(body, dict) else None
        if not isinstance(reference, str) or body.get("size") != size:
            continue
        item = InstalledModel(reference, path, size, str(body.get("revision") or ""))
        if reference not in found or mtime > found[reference][0]:
            found[reference] = (mtime, item)
    return sorted((item for _, item in found.values()), key=lambda i: i.reference)


def remove_reference(models_dir: Path, reference: str) -> int:
    """Delete every installed file (and part file and sidecar) of ``reference``. Returns how many files were removed."""
    root = Path(models_dir)
    removed = 0
    if not root.is_dir():
        return 0
    for sidecar in list(root.rglob("*" + SIDECAR_SUFFIX)):
        try:
            body = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(body, dict) or body.get("reference") != reference:
            continue
        path = sidecar.with_name(sidecar.name[: -len(SIDECAR_SUFFIX)])
        for victim in (path, path.with_name(path.name + PART_SUFFIX), sidecar):
            try:
                victim.unlink()
                removed += 1
            except FileNotFoundError:
                pass
        _prune_empty(path.parent, root)
    return removed


def _prune_empty(folder: Path, root: Path) -> None:
    """Remove the empty revision and repository folders left behind, never the models folder itself."""
    root = root.resolve()
    current = folder.resolve()
    while current != root and root in current.parents:
        try:
            current.rmdir()
        except OSError:
            return
        current = current.parent

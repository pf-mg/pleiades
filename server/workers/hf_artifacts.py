"""Hugging Face GGUF artifacts: what the Gateway resolves, stores and sends to a Worker.

A GGUF model is named ``hf.co/<owner>/<repo>[:<file-or-quant>]`` and approved at one ``revision`` (a commit id). At
approval or push time the Gateway asks the Hugging Face API for that revision and reads the file's SHA-256 and size
(``lfs.oid`` and ``lfs.size`` of the tree entry). The result is stored and sent to the Worker with the push or the
allocation. The Worker checks the download against it. A hash that comes from a Worker is never used.

The network call is injected (``FetchJson``), so tests use a fake. The default one uses verified TLS and follows no
redirect. ``ArtifactStore`` keeps one row per model reference: the latest approved artifact.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol
from urllib.parse import quote

logger = logging.getLogger(__name__)

HF_API_BASE = "https://huggingface.co"
REVISION = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
_HF_REFERENCE = re.compile(
    r"^(?:(?:https://)?(?:hf\.co|huggingface\.co)/)?"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9._-]{0,95})/(?P<repo>[A-Za-z0-9][A-Za-z0-9._-]{0,95})(?::(?P<selector>[A-Za-z0-9][A-Za-z0-9._-]{0,199}))?$"
)
_SHARD = re.compile(r"-\d{5}-of-\d{5}", re.IGNORECASE)

# Codes. All of them are keys of ``server.errors.ERROR_TABLE``.
INVALID_REVISION = "invalid_revision"
MODEL_NOT_FOUND = "model_not_found"
FILE_AMBIGUOUS = "hf_file_ambiguous"
HASH_UNAVAILABLE = "hf_hash_unavailable"
UNREACHABLE = "registry_unreachable"
INVALID_REFERENCE = "invalid_model_reference"


class HfResolveError(Exception):
    """The artifact could not be resolved. ``code`` is an Error_Code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class HfArtifact:
    """One GGUF file at one revision, with the hash and size Hugging Face publishes for it."""

    owner: str
    repo: str
    revision: str
    file: str
    sha256: str
    size: int

    def to_wire(self) -> dict[str, Any]:
        """The ``artifact`` object of the ``model_push`` and ``allocation`` messages."""
        return {
            "owner": self.owner, "repo": self.repo, "revision": self.revision,
            "file": self.file, "sha256": self.sha256, "size": self.size,
        }

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any]) -> "HfArtifact":
        return cls(str(raw["owner"]), str(raw["repo"]), str(raw["revision"]), str(raw["file"]), str(raw["sha256"]), int(raw["size"]))


@dataclass(frozen=True)
class HfReference:
    owner: str
    repo: str
    selector: Optional[str]


def parse_hf_reference(raw: object) -> Optional[HfReference]:
    """``hf.co/<owner>/<repo>[:<file-or-quant>]`` (also ``huggingface.co/...`` or the bare ``owner/repo``), or ``None``."""
    if not isinstance(raw, str) or ".." in raw:
        return None
    match = _HF_REFERENCE.match(raw)
    if match is None:
        return None
    return HfReference(match.group("owner"), match.group("repo"), match.group("selector"))


def valid_revision(value: object) -> bool:
    return isinstance(value, str) and REVISION.match(value) is not None


def select_file(entries: list[Mapping[str, Any]], selector: Optional[str]) -> Mapping[str, Any]:
    """The one GGUF entry the selector names: an exact file name, or a quantization such as ``Q4_K_M``.

    Raises ``model_not_found`` when nothing matches and ``hf_file_ambiguous`` when several do. A split model
    (``-00001-of-00003``) is not supported and counts as ambiguous.
    """
    ggufs = [e for e in entries if e.get("type") == "file" and str(e.get("path", "")).lower().endswith(".gguf")]
    if selector and selector.lower().endswith(".gguf"):
        exact = [e for e in ggufs if e["path"] == selector] or [e for e in ggufs if str(e["path"]).rsplit("/", 1)[-1] == selector]
        found = exact
    elif selector:
        token = re.compile(rf"(?<![A-Za-z0-9]){re.escape(selector)}(?![A-Za-z0-9])", re.IGNORECASE)
        found = [e for e in ggufs if token.search(str(e["path"]).rsplit("/", 1)[-1])]
    else:
        found = ggufs
    if not found:
        raise HfResolveError(MODEL_NOT_FOUND)
    if len(found) > 1 or _SHARD.search(str(found[0]["path"])):
        raise HfResolveError(FILE_AMBIGUOUS)
    return found[0]


def artifact_from_entry(ref: HfReference, revision: str, entry: Mapping[str, Any]) -> HfArtifact:
    lfs = entry.get("lfs")
    sha = str(lfs.get("oid", "")).lower() if isinstance(lfs, Mapping) else ""
    size = lfs.get("size") if isinstance(lfs, Mapping) else None
    if not SHA256.match(sha) or not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise HfResolveError(HASH_UNAVAILABLE)  # a file outside LFS has only a git hash: it cannot be checked
    return HfArtifact(ref.owner, ref.repo, revision, str(entry["path"]), sha, size)


@dataclass(frozen=True)
class Page:
    """One API response: the JSON body and the ``rel="next"`` URL of the ``Link`` header, if any."""
    body: Any
    next_url: Optional[str] = None
FetchJson = Callable[[str, Mapping[str, str]], Awaitable[Any]]  # returns the JSON body or a ``Page``
MAX_TREE_PAGES = 50
_LINK_NEXT = re.compile(r"<([^>]+)>\s*;\s*rel=\"?next\"?", re.IGNORECASE)
def next_link(header: Optional[str]) -> Optional[str]:
    match = _LINK_NEXT.search(header or "")
    return match.group(1) if match else None


async def default_fetch(url: str, headers: Mapping[str, str]) -> Page:
    """GET ``url`` with verified TLS, no proxy from the environment and no redirect. Returns the body and the next page link."""
    import httpx  # noqa: PLC0415

    try:
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            res = await client.get(url, headers=dict(headers))
    except httpx.HTTPError:
        raise HfResolveError(UNREACHABLE) from None
    if res.status_code in (401, 403, 404):
        raise HfResolveError(MODEL_NOT_FOUND)
    if res.status_code != 200:
        raise HfResolveError(UNREACHABLE)
    try:
        return Page(res.json(), next_link(res.headers.get("link")))
    except ValueError:
        raise HfResolveError(UNREACHABLE) from None


class HfResolver:
    """Resolves a reference and a revision into an ``HfArtifact`` with the Hugging Face API.

    ``token`` (optional, for a gated repository) is sent to the API only and never logged.
    """

    def __init__(self, fetch: FetchJson = default_fetch, token: Optional[str] = None, base_url: str = HF_API_BASE) -> None:
        self._fetch, self._token, self._base = fetch, token, base_url.rstrip("/")

    async def resolve(self, reference: str, revision: str) -> HfArtifact:
        ref = parse_hf_reference(reference)
        if ref is None:
            raise HfResolveError(INVALID_REFERENCE)
        if not valid_revision(revision):
            raise HfResolveError(INVALID_REVISION)
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        repo = f"{self._base}/api/models/{quote(ref.owner)}/{quote(ref.repo)}"
        info = _body(await self._fetch(f"{repo}/revision/{revision}", headers))
        if not isinstance(info, Mapping) or info.get("sha") != revision:
            raise HfResolveError(INVALID_REVISION)  # the API did not confirm this exact commit
        entries = await self._tree(f"{repo}/tree/{revision}?recursive=true", headers, ref.selector)
        entry = select_file(entries, ref.selector)
        return artifact_from_entry(ref, revision, entry)


    async def _tree(self, url: str, headers: Mapping[str, str], selector: Optional[str]) -> list[Mapping[str, Any]]:
        """The tree entries, following the ``Link`` cursor. An exact file name stops at the page that holds it; any
        other selector reads every page, because a second match makes it ambiguous."""
        exact = bool(selector and selector.lower().endswith(".gguf"))
        entries: list[Mapping[str, Any]] = []
        next_url: Optional[str] = url
        for _ in range(MAX_TREE_PAGES):
            if next_url is None:
                break
            if not next_url.startswith(self._base + "/"):
                raise HfResolveError(UNREACHABLE)  # a cursor that leaves the API host is not followed
            result = await self._fetch(next_url, headers)
            body = _body(result)
            if not isinstance(body, list):
                raise HfResolveError(UNREACHABLE)
            entries.extend(e for e in body if isinstance(e, Mapping))
            next_url = result.next_url if isinstance(result, Page) else None
            if exact:
                try:
                    select_file(entries, selector)
                    break
                except HfResolveError:
                    pass
        else:
            if next_url is not None:
                raise HfResolveError(UNREACHABLE)
        return entries
def _body(result: Any) -> Any:
    return result.body if isinstance(result, Page) else result
# -- store ------------------------------------------------------------------------------


class ArtifactStore(Protocol):
    async def put(self, model: str, artifact: HfArtifact, approved_by: str = "") -> None: ...

    async def get(self, model: str) -> Optional[HfArtifact]: ...


class MemoryArtifactStore:
    def __init__(self) -> None:
        self._rows: dict[str, HfArtifact] = {}

    async def put(self, model: str, artifact: HfArtifact, approved_by: str = "") -> None:
        self._rows[model] = artifact

    async def get(self, model: str) -> Optional[HfArtifact]:
        return self._rows.get(model)


class PostgresArtifactStore:
    """``pleiades.model_artifacts`` through SQLAlchemy, run in a worker thread. One row per model reference."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    async def put(self, model: str, artifact: HfArtifact, approved_by: str = "") -> None:
        await asyncio.to_thread(self._put, model, artifact, approved_by, datetime.now(timezone.utc))

    def _put(self, model: str, a: HfArtifact, approved_by: str, now: datetime) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."model_artifacts" '
                    "(model, owner, repo, revision, file, sha256, size_bytes, approved_by, resolved_at) "
                    "VALUES (:m, :o, :r, :rev, :f, :sha, :size, :by, :now) "
                    "ON CONFLICT (model) DO UPDATE SET owner = EXCLUDED.owner, repo = EXCLUDED.repo, "
                    "revision = EXCLUDED.revision, file = EXCLUDED.file, sha256 = EXCLUDED.sha256, "
                    "size_bytes = EXCLUDED.size_bytes, approved_by = EXCLUDED.approved_by, resolved_at = EXCLUDED.resolved_at"
                ),
                {"m": model, "o": a.owner, "r": a.repo, "rev": a.revision, "f": a.file, "sha": a.sha256, "size": a.size, "by": approved_by, "now": now},
            )

    async def get(self, model: str) -> Optional[HfArtifact]:
        return await asyncio.to_thread(self._get, model)

    def _get(self, model: str) -> Optional[HfArtifact]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'SELECT owner, repo, revision, file, sha256, size_bytes FROM "pleiades"."model_artifacts" WHERE model = :m'
                ),
                {"m": model},
            ).first()
        return None if row is None else HfArtifact(row.owner, row.repo, row.revision, row.file, row.sha256, int(row.size_bytes))

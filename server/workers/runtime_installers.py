"""Runtime installer distribution (Ollama): pure scheduling and planning helpers."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import SplitResult, unquote, urljoin, urlsplit

import certifi
import httpx

from server.audit import AuditEvent, AuditSink

logger = logging.getLogger(__name__)

CHECK_INTERVAL = timedelta(days=7)


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def next_run_delay(state: Any, now: datetime, has_installer: bool) -> float:
    """Seconds to wait before the next release check.

    0 when there is no installer or no recorded check; otherwise
    max(0, last_check_at + 7 days - now), capped at 7 days.
    """
    if not has_installer or not state:
        return 0.0
    raw = state.get("last_check_at") if isinstance(state, dict) else getattr(state, "last_check_at", None)
    last = _parse_time(raw)
    if last is None:
        return 0.0
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    delay = (last + CHECK_INTERVAL - now).total_seconds()
    return min(max(0.0, delay), CHECK_INTERVAL.total_seconds())


DOWNLOAD_HOST = "github.com"
DOWNLOAD_PATH_PREFIX = "/ollama/ollama/releases/download/"
REDIRECT_HOSTS = frozenset(
    {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
)


def _https_parts(url: Any) -> SplitResult | None:
    """Parse `url` and return it only when it is https, has no user info and uses port 443."""
    if not isinstance(url, str) or not url or any(ord(c) < 0x21 or ord(c) == 0x7F for c in url):
        return None
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname:
        return None
    if "@" in parts.netloc or port not in (None, 443):
        return None
    return parts


def allowed_download_url(url: Any) -> bool:
    """True only for https://github.com/ollama/ollama/releases/download/... URLs."""
    parts = _https_parts(url)
    if parts is None or parts.hostname != DOWNLOAD_HOST:
        return False
    path = unquote(parts.path)
    if not path.startswith(DOWNLOAD_PATH_PREFIX) or "\\" in path:
        return False
    return ".." not in path.split("/")


def allowed_redirect(url: Any) -> bool:
    """True only for https URLs whose host is one of the GitHub download hosts."""
    parts = _https_parts(url)
    return parts is not None and parts.hostname in REDIRECT_HOSTS


MANIFEST_NAME = "manifest.json"
STATE_NAME = "state.json"
INSTALLER_PREFIX = "OllamaSetup-"
INSTALLER_SUFFIX = ".exe"
TEMP_PREFIX = ".download-"
_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")


@dataclass(frozen=True)
class Download:
    tag: str
    url: str
    size: int
    sha256: str
    published_at: str | None = None


@dataclass(frozen=True)
class Manifest:
    tag: str
    file: str
    size: int
    sha256: str
    published_at: str | None = None
    fetched_at: str | None = None
    runtime: str = "ollama"
    platform: str = "windows-x64"


@dataclass(frozen=True)
class CheckState:
    last_check_at: str | None
    result: str
    tag: str | None = None
    cause: str | None = None


@dataclass(frozen=True)
class Unchanged:
    tag: str


@dataclass(frozen=True)
class Invalid:
    reason: str


ASSET_NAME = "OllamaSetup.exe"
MAX_INSTALLER_SIZE = 4 * 1024**3
_DIGEST_RE = re.compile(r"^sha256:([0-9a-fA-F]{64})$")


def plan_release(release: Any, current: Manifest | None) -> Unchanged | Download | Invalid:
    """Decide what to do with a GitHub release document.

    Invalid for drafts, prereleases, malformed tags, anything but exactly one
    OllamaSetup.exe asset, a missing or malformed sha256 digest, a size outside
    1 byte..4 GiB or a URL refused by allowed_download_url. Unchanged when the
    tag equals the current tag, Download otherwise.
    """
    if not isinstance(release, dict):
        return Invalid("release_not_object")
    if release.get("draft") is not False or release.get("prerelease") is not False:
        return Invalid("draft_or_prerelease")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not _TAG_RE.fullmatch(tag):
        return Invalid("bad_tag")
    assets = release.get("assets")
    if not isinstance(assets, list):
        return Invalid("no_assets")
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == ASSET_NAME]
    if len(matches) != 1:
        return Invalid("asset_count")
    asset = matches[0]
    digest = asset.get("digest")
    found = _DIGEST_RE.match(digest) if isinstance(digest, str) else None
    if not found:
        return Invalid("bad_digest")
    size = asset.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= MAX_INSTALLER_SIZE:
        return Invalid("bad_size")
    url = asset.get("browser_download_url")
    if not allowed_download_url(url):
        return Invalid("bad_url")
    if current is not None and current.tag == tag:
        return Unchanged(tag)
    published = release.get("published_at")
    return Download(
        tag=tag,
        url=url,
        size=size,
        sha256=found.group(1).lower(),
        published_at=published if isinstance(published, str) else None,
    )


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fsync_dir(path: Path) -> None:
    """Best effort: flush the directory entry (not supported on Windows)."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class RuntimeStore:
    """Persistent folder holding the Ollama installer, manifest.json and state.json."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def _write_json(self, name: str, payload: dict[str, Any]) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        tmp = self.path / f"{name}.tmp"
        try:
            with open(tmp, "wb") as handle:
                handle.write(json.dumps(payload, indent=2).encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path / name)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        _fsync_dir(self.path)

    def manifest(self) -> Manifest | None:
        """The stored manifest, or None when it is missing, unreadable or its file is absent or has another size."""
        try:
            raw = json.loads((self.path / MANIFEST_NAME).read_text(encoding="utf-8"))
            tag, file, size, digest = raw["tag"], raw["file"], raw["size"], raw["sha256"]
            if (
                not isinstance(tag, str)
                or not _TAG_RE.match(tag)
                or file != f"{INSTALLER_PREFIX}{tag}{INSTALLER_SUFFIX}"
                or isinstance(size, bool)
                or not isinstance(size, int)
                or not isinstance(digest, str)
            ):
                return None
            if (self.path / file).stat().st_size != size:
                return None
            return Manifest(
                tag=tag,
                file=file,
                size=size,
                sha256=digest,
                published_at=raw.get("published_at"),
                fetched_at=raw.get("fetched_at"),
                runtime=raw.get("runtime", "ollama"),
                platform=raw.get("platform", "windows-x64"),
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def state(self) -> CheckState | None:
        try:
            raw = json.loads((self.path / STATE_NAME).read_text(encoding="utf-8"))
            return CheckState(
                last_check_at=raw.get("last_check_at"),
                result=str(raw["result"]),
                tag=raw.get("tag"),
                cause=raw.get("cause"),
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def record(self, state: CheckState) -> None:
        """Write state.json through a temporary file and os.replace."""
        self._write_json(STATE_NAME, asdict(state))

    def temp_file(self) -> Path:
        """A new empty `.download-<random>` file in the store folder (same file system as the final name)."""
        self.path.mkdir(parents=True, exist_ok=True)
        while True:
            candidate = self.path / f"{TEMP_PREFIX}{secrets.token_hex(8)}"
            try:
                fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            os.close(fd)
            return candidate

    def install(self, temp: str | os.PathLike[str], download: Download, now: datetime | None = None) -> Manifest:
        """Rename `temp` to OllamaSetup-<tag>.exe, fsync and os.replace manifest.json, then delete older files."""
        if not _TAG_RE.match(download.tag):
            raise ValueError("invalid tag")
        temp = Path(temp)
        name = f"{INSTALLER_PREFIX}{download.tag}{INSTALLER_SUFFIX}"
        final = self.path / name
        fetched = _utc_iso(now or datetime.now(timezone.utc))
        manifest = Manifest(
            tag=download.tag,
            file=name,
            size=download.size,
            sha256=download.sha256,
            published_at=download.published_at,
            fetched_at=fetched,
        )
        previous = self.manifest()
        os.replace(temp, final)
        try:
            self._write_json(MANIFEST_NAME, asdict(manifest))
        except BaseException:
            # The manifest still names the old file: do not leave the new one behind (it can be 2 GB).
            if previous is None or previous.file != name:
                final.unlink(missing_ok=True)
            raise
        self._cleanup(keep=name)
        return manifest

    def _cleanup(self, keep: str) -> None:
        for entry in self.path.iterdir():
            n = entry.name
            stale = (
                n.startswith(INSTALLER_PREFIX) and n.endswith(INSTALLER_SUFFIX) and n != keep
            ) or n.startswith(TEMP_PREFIX)
            if stale:
                try:
                    entry.unlink()
                except OSError:
                    pass


def valid_installer_name(name: Any, manifest: Manifest | None) -> bool:
    """True only for the exact `file` of the manifest (always OllamaSetup-<tag>.exe)."""
    if manifest is None or not isinstance(name, str) or not name:
        return False
    return name == manifest.file


RELEASE_API_URL = "https://api.github.com/repos/ollama/ollama/releases/latest"
USER_AGENT = "pleiades-gateway"
CHUNK_SIZE = 1024 * 1024
MAX_REDIRECTS = 5
CONNECT_TIMEOUT = 30.0
CHUNK_TIMEOUT = 60.0
TOTAL_DOWNLOAD_TIMEOUT = 2 * 3600.0
MAX_RELEASE_DOCUMENT = 4 * 1024 * 1024
SYSTEM_ACTOR = "system"
AUDIT_ACTION = "runtime_installer.check"
AUDIT_TARGET = "ollama"
MIN_LOOP_PAUSE = 900.0  # retry pause while there is no installer yet (keeps GitHub's anonymous API limit safe)
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


class CheckFailure(Exception):
    """A failed check: `cause` is the short code kept in state.json, the audit event and the log line."""

    def __init__(self, cause: str, message: str) -> None:
        super().__init__(message)
        self.cause = cause
        self.message = message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def build_http_client() -> httpx.AsyncClient:
    """Client for GitHub: public CA bundle (certifi), proxy variables honoured, no automatic redirects."""
    return httpx.AsyncClient(
        verify=certifi.where(),
        trust_env=True,
        follow_redirects=False,
        timeout=httpx.Timeout(CHUNK_TIMEOUT, connect=CONNECT_TIMEOUT),
    )


class ReleaseChecker:
    """Checks the GitHub releases of ollama/ollama and keeps the newest OllamaSetup.exe in the store.

    `http` is an `httpx.AsyncClient` (tests pass one with a `MockTransport`); without it every run builds
    its own with `build_http_client`.
    """

    def __init__(
        self,
        store: RuntimeStore,
        http: httpx.AsyncClient | None,
        audit: AuditSink,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._store = store
        self._http = http
        self._audit = audit
        self._clock = clock

    async def check_once(self) -> CheckState:
        """One check: never raises (except cancellation); returns the state it recorded."""
        client = self._http or build_http_client()
        try:
            try:
                state = await self._check(client)
            except CheckFailure as failure:
                state = self._failed(failure.cause, failure.message)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001
                state = self._failed("network", f"unexpected {type(error).__name__}")
        finally:
            if self._http is None:
                await client.aclose()
        await self._finish(state)
        return state

    async def run(self) -> None:
        """Forever: wait `next_run_delay`, check once, repeat. Only cancellation ends it."""
        while True:
            try:
                delay = next_run_delay(self._store.state(), self._clock(), self._store.manifest() is not None)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                delay = 0.0
            if delay > 0:
                await asyncio.sleep(delay)
            await self.check_once()
            if delay <= 0:
                # A check always records a state; this guard only prevents a hot loop if it could not be written.
                await asyncio.sleep(MIN_LOOP_PAUSE)

    def _failed(self, cause: str, message: str) -> CheckState:
        logger.warning("runtime installer check failed cause=%s: %s", cause, message)
        return CheckState(last_check_at=_utc_iso(self._clock()), result="failed", cause=cause)

    async def _finish(self, state: CheckState) -> None:
        try:
            self._store.record(state)
        except OSError:
            logger.warning("runtime installer check state could not be written cause=disk")
        if state.result == "failed":
            result, details = "failure", {"cause": state.cause}
        else:
            result, details = "success", {"outcome": state.result, "tag": state.tag}
        try:
            await self._audit(AuditEvent(SYSTEM_ACTOR, AUDIT_ACTION, AUDIT_TARGET, "", result, details))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("runtime installer check audit event could not be stored")

    async def _check(self, client: httpx.AsyncClient) -> CheckState:
        release = await self._fetch_release(client)
        plan = plan_release(release, self._store.manifest())
        now = _utc_iso(self._clock())
        if isinstance(plan, Invalid):
            raise CheckFailure("invalid_release", plan.reason)
        if isinstance(plan, Unchanged):
            return CheckState(last_check_at=now, result="unchanged", tag=plan.tag)
        try:
            await asyncio.wait_for(self._download(client, plan), TOTAL_DOWNLOAD_TIMEOUT)
        except asyncio.TimeoutError:
            raise CheckFailure("timeout", "download took longer than 2 hours") from None
        return CheckState(last_check_at=_utc_iso(self._clock()), result="updated", tag=plan.tag)

    async def _fetch_release(self, client: httpx.AsyncClient) -> Any:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
        try:
            response = await client.get(RELEASE_API_URL, headers=headers)
        except httpx.TimeoutException:
            raise CheckFailure("timeout", "GitHub API did not answer in time") from None
        except httpx.HTTPError as error:
            raise CheckFailure("network", f"GitHub API unreachable ({type(error).__name__})") from None
        if response.status_code != 200:
            raise CheckFailure(f"github_http_{response.status_code}", "GitHub API refused the request")
        if len(response.content) > MAX_RELEASE_DOCUMENT:
            raise CheckFailure("invalid_release", "release document too large")
        try:
            return response.json()
        except ValueError:
            raise CheckFailure("invalid_release", "release document is not JSON") from None

    async def _open(self, client: httpx.AsyncClient, url: str) -> httpx.Response:
        """GET `url` as a stream, following redirects by hand (at most 5, each one allowlisted)."""
        for hop in range(MAX_REDIRECTS + 1):
            request = client.build_request("GET", url, headers={"User-Agent": USER_AGENT})
            response = await client.send(request, stream=True)
            if response.status_code not in _REDIRECT_STATUSES:
                return response
            location = response.headers.get("location")
            await response.aclose()
            if hop == MAX_REDIRECTS:
                raise CheckFailure("redirect", "too many redirects")
            target = urljoin(url, location) if location else ""
            if not allowed_redirect(target):
                raise CheckFailure("redirect", "redirect outside the allowed hosts")
            url = target
        raise CheckFailure("redirect", "too many redirects")  # pragma: no cover

    async def _download(self, client: httpx.AsyncClient, plan: Download) -> None:
        try:
            temp = self._store.temp_file()
        except OSError as error:
            raise CheckFailure("disk", f"cannot create temporary file ({type(error).__name__})") from None
        try:
            await self._fetch_to(client, plan, temp)
            try:
                self._store.install(temp, plan, self._clock())
            except OSError as error:
                raise CheckFailure("disk", f"cannot install the file ({type(error).__name__})") from None
        finally:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    async def _fetch_to(self, client: httpx.AsyncClient, plan: Download, temp: Path) -> None:
        digest = hashlib.sha256()
        received = 0
        try:
            response = await self._open(client, plan.url)
            try:
                if response.status_code != 200:
                    raise CheckFailure(f"github_http_{response.status_code}", "download refused")
                with open(temp, "wb") as handle:
                    async for chunk in response.aiter_bytes(CHUNK_SIZE):
                        received += len(chunk)
                        if received > plan.size:
                            raise CheckFailure("size_mismatch", "body larger than announced")
                        digest.update(chunk)
                        try:
                            await asyncio.to_thread(handle.write, chunk)
                        except OSError as error:
                            raise CheckFailure("disk", f"write failed ({type(error).__name__})") from None
                    try:
                        handle.flush()
                        os.fsync(handle.fileno())
                    except OSError as error:
                        raise CheckFailure("disk", f"write failed ({type(error).__name__})") from None
            finally:
                await response.aclose()
        except httpx.TimeoutException:
            raise CheckFailure("timeout", "download stalled") from None
        except httpx.HTTPError as error:
            raise CheckFailure("network", f"download failed ({type(error).__name__})") from None
        except OSError as error:
            raise CheckFailure("disk", f"cannot write the file ({type(error).__name__})") from None
        if received != plan.size:
            raise CheckFailure("size_mismatch", "body smaller than announced")
        if digest.hexdigest() != plan.sha256:
            raise CheckFailure("digest_mismatch", "SHA-256 differs from the GitHub digest")

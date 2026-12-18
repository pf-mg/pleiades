"""Unit tests for ReleaseChecker.check_once with httpx.MockTransport (Requirements 1.9, 1.11)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timezone

import httpx
import pytest

from server.workers import runtime_installers as ri
from server.workers.runtime_installers import (
    Download,
    ReleaseChecker,
    RuntimeStore,
)

NOW = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
OLD_TAG = "v0.1.0"
NEW_TAG = "v0.2.0"
BODY = b"installer-bytes" * 10
URL = f"https://github.com{ri.DOWNLOAD_PATH_PREFIX}{NEW_TAG}/OllamaSetup.exe"
LOGGER = "server.workers.runtime_installers"


def release(tag=NEW_TAG, body=BODY, **overrides):
    doc = {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "published_at": "2025-01-01T00:00:00Z",
        "assets": [
            {
                "name": "OllamaSetup.exe",
                "size": len(body),
                "digest": "sha256:" + hashlib.sha256(body).hexdigest(),
                "browser_download_url": f"https://github.com{ri.DOWNLOAD_PATH_PREFIX}{tag}/OllamaSetup.exe",
            }
        ],
    }
    doc.update(overrides)
    return doc


class Audit:
    def __init__(self):
        self.events = []

    async def __call__(self, event):
        self.events.append(event)


def make_store(tmp_path, with_old=True):
    store = RuntimeStore(tmp_path / "store")
    if with_old:
        temp = store.temp_file()
        temp.write_bytes(b"old")
        store.install(temp, Download(OLD_TAG, "u", 3, hashlib.sha256(b"old").hexdigest()), NOW)
    return store


def snapshot(store):
    path = store.path / ri.MANIFEST_NAME
    return path.read_bytes() if path.exists() else None


def run(store, handler):
    audit = Audit()

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            checker = ReleaseChecker(store, http, audit, clock=lambda: NOW)
            return await checker.check_once()

    return asyncio.run(scenario()), audit


def api_handler(doc, download=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json=doc)
        return download(request) if download else httpx.Response(200, content=BODY)

    return handler


def assert_failed(state, audit, cause, caplog, store, before):
    assert state.result == "failed" and state.cause == cause
    assert store.state().cause == cause
    assert snapshot(store) == before
    assert len(audit.events) == 1
    event = audit.events[0]
    assert (event.actor, event.action, event.target) == ("system", "runtime_installer.check", "ollama")
    assert event.result == "failure" and event.details == {"cause": cause}
    lines = [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]
    assert len(lines) == 1 and f"cause={cause}" in lines[0].getMessage()
    assert not [p for p in store.path.iterdir() if p.name.startswith(ri.TEMP_PREFIX)]


def test_unchanged(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)
    state, audit = run(store, api_handler(release(tag=OLD_TAG, body=b"old")))
    assert (state.result, state.tag) == ("unchanged", OLD_TAG)
    assert snapshot(store) == before
    assert store.state().result == "unchanged"
    assert audit.events[0].result == "success"
    assert audit.events[0].details == {"outcome": "unchanged", "tag": OLD_TAG}
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_updated(tmp_path, caplog):
    store = make_store(tmp_path)
    state, audit = run(store, api_handler(release()))
    assert (state.result, state.tag) == ("updated", NEW_TAG)
    manifest = store.manifest()
    assert manifest.tag == NEW_TAG and manifest.sha256 == hashlib.sha256(BODY).hexdigest()
    assert (store.path / manifest.file).read_bytes() == BODY
    assert not (store.path / f"OllamaSetup-{OLD_TAG}.exe").exists()
    assert audit.events[0].details == {"outcome": "updated", "tag": NEW_TAG}
    assert audit.events[0].result == "success"
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_network_error(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)

    def handler(request):
        raise httpx.ConnectError("boom")

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, handler)
    assert_failed(state, audit, "network", caplog, store, before)


def test_github_http_error(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, lambda request: httpx.Response(503))
    assert_failed(state, audit, "github_http_503", caplog, store, before)


def test_invalid_release(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, api_handler(release(prerelease=True)))
    assert_failed(state, audit, "invalid_release", caplog, store, before)


def test_redirect_outside_allowlist(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)
    handler = api_handler(
        release(), download=lambda request: httpx.Response(302, headers={"location": "https://evil.example/x.exe"})
    )
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, handler)
    assert_failed(state, audit, "redirect", caplog, store, before)


def test_body_larger_than_announced(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)
    handler = api_handler(release(), download=lambda request: httpx.Response(200, content=BODY + b"extra"))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, handler)
    assert_failed(state, audit, "size_mismatch", caplog, store, before)


def test_digest_mismatch(tmp_path, caplog):
    store = make_store(tmp_path)
    before = snapshot(store)
    tampered = b"X" * len(BODY)
    handler = api_handler(release(), download=lambda request: httpx.Response(200, content=tampered))
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, handler)
    assert_failed(state, audit, "digest_mismatch", caplog, store, before)


def test_disk_error(tmp_path, caplog, monkeypatch):
    store = make_store(tmp_path)
    before = snapshot(store)

    def broken_install(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(store, "install", broken_install)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, api_handler(release()))
    assert_failed(state, audit, "disk", caplog, store, before)


def test_disk_error_creating_temp_file(tmp_path, caplog, monkeypatch):
    store = make_store(tmp_path)
    before = snapshot(store)

    def broken_temp():
        raise OSError("read-only")

    monkeypatch.setattr(store, "temp_file", broken_temp)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        state, audit = run(store, api_handler(release()))
    assert_failed(state, audit, "disk", caplog, store, before)

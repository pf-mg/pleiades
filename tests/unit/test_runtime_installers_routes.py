import asyncio
import hashlib

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.testclient import TestClient

from server.workers.install import build_router
from server.workers.runtime_installers import Download

PREFIX = "/runtime-installers/ollama/"
ADMIN = "/pleiades/admin/workers/runtime-installers"
BODY = bytes(range(256)) * 8
TAG = "v0.9.1"
NAME = f"OllamaSetup-{TAG}.exe"


def mk(tmp, admin=lambda: "a", env=None):
    app = FastAPI()
    router = build_router(
        tls_dir=tmp,
        admin_dependency=admin,
        env={"PLEIADES_RUNTIME_INSTALLERS_DIR": str(tmp / "store"), **(env or {})},
    )
    app.include_router(router)
    return TestClient(app), router


def fill(router):
    store = router.runtime_store
    temp = store.temp_file()
    temp.write_bytes(BODY)
    digest = hashlib.sha256(BODY).hexdigest()
    return store.install(temp, Download(tag=TAG, url="https://github.com/x", size=len(BODY), sha256=digest))


def test_empty_store_returns_404(tmp_path):
    c, _ = mk(tmp_path)
    for path in (PREFIX + "manifest.json", PREFIX + NAME):
        for method in ("GET", "HEAD"):
            assert c.request(method, path).status_code == 404


def test_manifest_is_served(tmp_path):
    c, r = mk(tmp_path)
    m = fill(r)
    res = c.get(PREFIX + "manifest.json")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/json")
    body = res.json()
    assert body["tag"] == TAG and body["file"] == NAME and body["size"] == len(BODY) and body["sha256"] == m.sha256


def test_installer_get_returns_exact_bytes(tmp_path):
    c, r = mk(tmp_path)
    fill(r)
    res = c.get(PREFIX + NAME)
    assert res.status_code == 200
    assert res.content == BODY
    assert res.headers["accept-ranges"] == "bytes"


def test_unknown_names_return_404(tmp_path):
    c, r = mk(tmp_path)
    fill(r)
    for name in ("OllamaSetup-v0.0.1.exe", "manifest.json.bak", "state.json", "..%2Fstate.json"):
        assert c.get(PREFIX + name).status_code == 404


def test_head_has_headers_and_no_body(tmp_path):
    c, r = mk(tmp_path)
    fill(r)
    res = c.head(PREFIX + NAME)
    assert res.status_code == 200
    assert res.content == b""
    assert res.headers["content-length"] == str(len(BODY))
    assert c.head(PREFIX + "manifest.json").status_code == 200


def test_range_returns_partial_content(tmp_path):
    c, r = mk(tmp_path)
    fill(r)
    res = c.get(PREFIX + NAME, headers={"Range": "bytes=10-99"})
    assert res.status_code == 206
    assert res.content == BODY[10:100]
    assert res.headers["content-range"] == f"bytes 10-99/{len(BODY)}"
    tail = c.get(PREFIX + NAME, headers={"Range": "bytes=-16"})
    assert tail.status_code == 206 and tail.content == BODY[-16:]


def test_installer_route_returns_file_response(tmp_path):
    _, r = mk(tmp_path)
    fill(r)
    route = next(x for x in r.routes if getattr(x, "path", "") == PREFIX + "{name}")
    resp = asyncio.run(route.endpoint(NAME))
    assert isinstance(resp, FileResponse)
    assert resp.path == r.runtime_store.path / NAME
    try:
        asyncio.run(route.endpoint("other.exe"))
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("expected 404")


def test_worker_routes_do_not_need_admin(tmp_path):
    def deny():
        raise HTTPException(401)

    c, r = mk(tmp_path, admin=deny)
    fill(r)
    assert c.get(PREFIX + "manifest.json").status_code == 200
    assert c.get(PREFIX + NAME).status_code == 200


def test_admin_route_requires_admin_dependency(tmp_path):
    def deny():
        raise HTTPException(401)

    c, r = mk(tmp_path, admin=deny)
    fill(r)
    assert c.get(ADMIN).status_code == 401


def test_admin_route_reports_filled_store(tmp_path):
    c, r = mk(tmp_path)
    m = fill(r)
    o = c.get(ADMIN).json()["ollama"]
    assert o["tag"] == TAG and o["size"] == len(BODY) and o["fetched_at"] == m.fetched_at
    assert o["check_enabled"] is True

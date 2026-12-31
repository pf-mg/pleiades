"""Smoke test of the fake OpenAI-compatible backend fixture."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request

import httpx
import pytest

from tests.server.fixtures.fake_backend import FakeBackend


def test_models_chat_stream_reasoning_and_multipart() -> None:
    with FakeBackend() as fb:
        fb.reasoning = True
        with httpx.Client(base_url=fb.base_url, timeout=5) as c:
            ids = [m["id"] for m in c.get("/models").json()["data"]]
            assert "fake-chat" in ids
            r = c.post("/chat/completions", json={"model": "fake-chat"})
            assert r.json()["choices"][0]["message"]["reasoning"]
            with c.stream("POST", "/chat/completions", json={"stream": True}) as s:
                lines = [ln for ln in s.iter_lines() if ln.startswith("data: ")]
            assert lines[-1] == "data: [DONE]"
            assert any("reasoning" in json.loads(ln[6:])["choices"][0]["delta"]
                       for ln in lines[:-1])
            t = c.post(
                "/audio/transcriptions",
                data={"model": "fake-whisper"},
                files={"file": ("a.wav", b"RIFF", "audio/wav")},
            )
            assert t.json() == {"text": "fake transcript"}
        mp = fb.requests[-1]["multipart"]
        assert mp["fields"]["model"] == "fake-whisper" and mp["file"]["size"] == 4


def test_429_and_timeout() -> None:
    with FakeBackend() as fb:
        fb.rate_limit = True
        r = httpx.post(fb.base_url + "/chat/completions", json={}, timeout=5)
        assert r.status_code == 429 and r.headers["retry-after"]
        fb.rate_limit = False
        fb.delay = 1.0
        with pytest.raises(httpx.TimeoutException):
            httpx.post(fb.base_url + "/chat/completions", json={}, timeout=0.2)


def test_tls_good_and_bad_certificate() -> None:
    with FakeBackend(tls="good") as fb:
        trusted = ssl.create_default_context(cafile=str(fb.ca_pem))
        assert httpx.get(fb.base_url + "/models", verify=trusted, timeout=5).status_code == 200
        with pytest.raises(httpx.ConnectError):
            httpx.get(fb.base_url + "/models", timeout=5)
    with FakeBackend(tls="bad") as fb:
        ctx = ssl.create_default_context()
        with pytest.raises((urllib.error.URLError, ssl.SSLError)):
            urllib.request.urlopen(fb.base_url + "/models", context=ctx, timeout=5)

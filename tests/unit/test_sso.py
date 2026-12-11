"""Panel SSO: the OIDC flow against a fake provider, the authorization rules and the blocked routes."""

from __future__ import annotations

import base64
import hashlib
import time
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey

from server.audit import AuditEvent
from server.auth.sso import (
    BINDING_COOKIE,
    CALLBACK_PATH,
    LOGIN_PATH,
    Identity,
    PasswordLoginBlockMiddleware,
    SsoConfig,
    SsoConfigError,
    SsoService,
    authorize,
    build_router,
    parse_emails,
)

ISSUER = "https://idp.test/realms/main"
CLIENT_ID = "pleiades-panel"
def mail(name: str) -> str:
    return name + chr(64) + "idp.test"


ADMIN = mail("admin")
KEY = RSAKey.generate_key(2048, parameters={"kid": "k1"})


class Provider:
    """Fake OIDC provider. ``claims`` are merged into the ID token it issues."""

    def __init__(self) -> None:
        self.claims: dict[str, Any] = {"email": ADMIN, "email_verified": True, "roles": ["panel-admin"]}
        self.override_nonce: Optional[str] = None
        self.challenge: Optional[str] = None
        self.nonce: Optional[str] = None
        self.token_requests: list[dict[str, str]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/auth",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/certs",
                },
            )
        if path.endswith("/certs"):
            return httpx.Response(200, json={"keys": [KEY.as_dict(private=False)]})
        if path.endswith("/token"):
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.token_requests.append(form)
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != self.challenge:
                return httpx.Response(400, json={"error": "invalid_grant"})
            claims = {
                "iss": ISSUER,
                "aud": CLIENT_ID,
                "exp": int(time.time()) + 300,
                "nonce": self.override_nonce or self.nonce,
                **self.claims,
            }
            id_token = jwt.encode({"alg": "RS256", "kid": "k1"}, claims, KEY)
            return httpx.Response(200, json={"access_token": "a", "token_type": "Bearer", "id_token": id_token})
        return httpx.Response(404)


class Harness:
    def __init__(self, config: SsoConfig) -> None:
        self.provider = Provider()
        self.sessions: list[str] = []
        self.events: list[AuditEvent] = []

        async def issue(email: str, request: Any) -> RedirectResponse:
            self.sessions.append(email)
            return RedirectResponse("/ui?login=success", status_code=303)

        async def audit(event: AuditEvent) -> None:
            self.events.append(event)

        service = SsoService(config, issue, audit=audit, transport=httpx.MockTransport(self.provider.handler))
        app = FastAPI()
        app.include_router(build_router(service))
        self.client = TestClient(app, base_url="https://panel.test", follow_redirects=False)

    def start(self) -> httpx.Response:
        response = self.client.get(LOGIN_PATH)
        assert response.status_code == 303
        query = parse_qs(urlparse(response.headers["location"]).query)
        self.provider.challenge = query["code_challenge"][0]
        self.provider.nonce = query["nonce"][0]
        self.state = query["state"][0]
        return response

    def finish(self, state: Optional[str] = None, code: str = "abc") -> httpx.Response:
        return self.client.get(CALLBACK_PATH, params={"code": code, "state": state or self.state})


def config(**changes: Any) -> SsoConfig:
    base: dict[str, Any] = {
        "issuer": ISSUER,
        "client_id": CLIENT_ID,
        "client_secret": "secret",
        "admin_emails": frozenset({ADMIN}),
        "required_role": "panel-admin",
    }
    return SsoConfig(**{**base, **changes})


@pytest.fixture
def harness() -> Harness:
    return Harness(config())


def test_login_sends_the_browser_to_the_provider_with_pkce_state_and_nonce(harness: Harness) -> None:
    response = harness.start()
    url = urlparse(response.headers["location"])
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == f"{ISSUER}/auth"
    assert query["response_type"] == ["code"]
    assert query["client_id"] == [CLIENT_ID]
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [f"https://panel.test{CALLBACK_PATH}"]
    assert query["state"][0] and query["nonce"][0]
    assert "openid" in query["scope"][0].split()
    assert BINDING_COOKIE in response.headers["set-cookie"]


def test_administrator_with_the_role_gets_a_session(harness: Harness) -> None:
    harness.start()
    response = harness.finish()
    assert response.status_code == 303
    assert response.headers["location"] == "/ui?login=success"
    assert harness.sessions == [ADMIN]
    assert harness.provider.token_requests[0]["code"] == "abc"
    assert harness.events[-1].result == "success" and harness.events[-1].actor == ADMIN


def test_email_outside_the_administrator_list_is_refused(harness: Harness) -> None:
    harness.provider.claims = {"email": mail("other"), "email_verified": True, "roles": ["panel-admin"]}
    harness.start()
    response = harness.finish()
    assert response.status_code == 403
    assert harness.sessions == []
    assert harness.events[-1].result == "denied"


def test_administrator_without_the_required_role_is_refused(harness: Harness) -> None:
    harness.provider.claims = {"email": ADMIN, "email_verified": True, "roles": ["plain-user"]}
    harness.start()
    assert harness.finish().status_code == 403
    assert harness.sessions == []


def test_unverified_email_is_refused(harness: Harness) -> None:
    harness.provider.claims = {"email": ADMIN, "email_verified": False, "roles": ["panel-admin"]}
    harness.start()
    assert harness.finish().status_code == 403
    assert harness.sessions == []


def test_id_token_with_another_nonce_is_refused(harness: Harness) -> None:
    harness.start()
    harness.provider.override_nonce = "not-the-nonce"
    assert harness.finish().status_code == 502
    assert harness.sessions == []


def test_callback_needs_a_known_state_and_the_browser_that_started_the_flow(harness: Harness) -> None:
    harness.start()
    assert harness.finish(state="forged").status_code == 403
    harness.start()
    harness.client.cookies.clear()
    assert harness.finish().status_code == 403
    assert harness.sessions == []
    assert harness.provider.token_requests == []


def test_a_state_works_once(harness: Harness) -> None:
    harness.start()
    assert harness.finish().status_code == 303
    assert harness.finish().status_code == 403
    assert harness.sessions == [ADMIN]


def test_provider_error_is_refused(harness: Harness) -> None:
    harness.start()
    response = harness.client.get(CALLBACK_PATH, params={"error": "access_denied", "state": harness.state})
    assert response.status_code == 403
    assert harness.sessions == []


def test_without_a_required_role_only_the_email_list_applies() -> None:
    harness = Harness(config(required_role=None))
    harness.provider.claims = {"email": ADMIN, "email_verified": True}
    harness.start()
    assert harness.finish().status_code == 303


def test_authorize_is_case_insensitive_on_the_configured_list() -> None:
    cfg = config(admin_emails=parse_emails(mail("Admin").title() + "; " + mail("second")))
    assert authorize(cfg, Identity(ADMIN, frozenset({"panel-admin"}))) is None
    assert authorize(cfg, Identity(mail("nobody"), frozenset({"panel-admin"}))) == "not_an_administrator"


def test_config_is_off_without_an_issuer_and_needs_the_client_when_on() -> None:
    assert SsoConfig.from_env({}) is None
    with pytest.raises(SsoConfigError):
        SsoConfig.from_env({"PLEIADES_SSO_ISSUER": ISSUER + "/"})
    loaded = SsoConfig.from_env(
        {
            "PLEIADES_SSO_ISSUER": ISSUER + "/",
            "PLEIADES_SSO_CLIENT_ID": CLIENT_ID,
            "PLEIADES_SSO_CLIENT_SECRET": "s",
            "PLEIADES_ADMIN_EMAILS": f"{ADMIN}, {mail('x')}",
            "PLEIADES_SSO_REQUIRED_ROLE": "panel-admin",
        }
    )
    assert loaded is not None
    assert loaded.issuer == ISSUER
    assert loaded.admin_emails == {ADMIN, mail("x")}
    assert loaded.required_role == "panel-admin"


def _gateway_stub(sso_enabled: bool) -> TestClient:
    app = FastAPI()
    hits: list[str] = []

    @app.post("/login")
    @app.post("/v2/login")
    @app.post("/v3/login")
    @app.get("/fallback/login")
    @app.get("/sso/callback")
    @app.get("/sso/debug/login")
    @app.get("/ui")
    async def reachable() -> dict[str, str]:
        hits.append("hit")
        return {"ok": "yes"}

    app.add_middleware(PasswordLoginBlockMiddleware, sso_enabled=sso_enabled)
    return TestClient(app, follow_redirects=False)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/login"),
        ("POST", "/v2/login"),
        ("POST", "/v3/login"),
        ("GET", "/fallback/login"),
        ("GET", "/sso/callback"),
        ("GET", "/sso/debug/login"),
    ],
)
def test_password_and_upstream_sso_routes_answer_404(method: str, path: str) -> None:
    for enabled in (True, False):
        response = _gateway_stub(enabled).request(method, path, data={"username": "a", "password": "b"})
        assert response.status_code == 404


def test_upstream_sso_entry_goes_to_the_pleiades_sign_in_only_when_sso_is_on() -> None:
    redirect = _gateway_stub(True).get("/sso/key/generate")
    assert redirect.status_code == 303 and redirect.headers["location"] == LOGIN_PATH
    assert _gateway_stub(False).get("/sso/key/generate").status_code == 404


def test_other_routes_pass_through() -> None:
    assert _gateway_stub(True).get("/ui").json() == {"ok": "yes"}

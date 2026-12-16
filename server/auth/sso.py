"""Panel sign-in by OpenID Connect (``/pleiades/sso/login`` and ``/pleiades/sso/callback``).

The panel of the upstream gateway has its own SSO, which depends on Enterprise features, so the
Pleiades server brings its own small OIDC client (``authlib``):

* authorization code flow with PKCE (S256), ``state`` and ``nonce``;
* the ID token is verified against the provider keys (issuer, audience, expiry, ``nonce``);
* only the e-mails in ``PLEIADES_ADMIN_EMAILS`` get in, and, when ``PLEIADES_SSO_REQUIRED_ROLE`` is
  set, only people whose token carries that role;
* the panel session is the one the gateway issues for its own sign-in, so the dashboard and the
  admin routes accept it unchanged.

``PasswordLoginBlockMiddleware`` answers 404 to every username and password sign-in route of the
gateway, so the master key stays a command-line and API credential. Nothing here imports the
gateway at import time, except ``litellm_session_issuer`` when it runs.

Configuration (all from the environment, so changing the provider needs no code):
``PLEIADES_SSO_ISSUER``, ``PLEIADES_SSO_CLIENT_ID``, ``PLEIADES_SSO_CLIENT_SECRET``,
``PLEIADES_ADMIN_EMAILS``, and optionally ``PLEIADES_SSO_REQUIRED_ROLE``, ``PLEIADES_SSO_ROLES_CLAIM``
(default ``roles``), ``PLEIADES_SSO_SCOPE`` and ``PLEIADES_SSO_REDIRECT_URI``.
"""

from __future__ import annotations

import hmac
import html
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional
from urllib.parse import quote

import httpx
from authlib.common.security import generate_token
from authlib.oauth2.rfc6749.parameters import prepare_grant_uri
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from server.audit import AuditEvent, AuditSink, log_sink
from server.auth.key_status import log_verification_failure, trust_bundle_verify
from server.errors import error_response

logger = logging.getLogger(__name__)

LOGIN_PATH = "/pleiades/sso/login"
CALLBACK_PATH = "/pleiades/sso/callback"
BINDING_COOKIE = "pleiades_sso_flow"
DEFAULT_SCOPE = "openid email profile"
DEFAULT_ROLES_CLAIM = "roles"
FLOW_SECONDS = 600
METADATA_SECONDS = 600
MAX_FLOWS = 1000
ID_TOKEN_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]
HTTP_TIMEOUT = 10.0

# Routes of the gateway that sign someone in with a user name and password, or through the
# SSO of the upstream panel. All of them answer 404.
BLOCKED_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/login"),
        ("POST", "/v2/login"),
        ("POST", "/v3/login"),
        ("POST", "/v3/login/exchange"),
        ("GET", "/fallback/login"),
    }
)
UPSTREAM_SSO_ENTRY = "/sso/key/generate"
UPSTREAM_SSO_PREFIX = "/sso/"


class SsoConfigError(ValueError):
    """The SSO environment is incomplete or invalid."""


@dataclass(frozen=True)
class SsoConfig:
    issuer: str
    client_id: str
    client_secret: str
    admin_emails: frozenset[str]
    required_role: Optional[str] = None
    roles_claim: str = DEFAULT_ROLES_CLAIM
    scope: str = DEFAULT_SCOPE
    redirect_uri: Optional[str] = None

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> Optional["SsoConfig"]:
        """The configuration, or ``None`` when ``PLEIADES_SSO_ISSUER`` is not set (SSO off)."""
        env = os.environ if env is None else env
        issuer = (env.get("PLEIADES_SSO_ISSUER") or "").strip().rstrip("/")
        if not issuer:
            return None
        client_id = (env.get("PLEIADES_SSO_CLIENT_ID") or "").strip()
        client_secret = (env.get("PLEIADES_SSO_CLIENT_SECRET") or "").strip()
        if not client_id or not client_secret:
            raise SsoConfigError("PLEIADES_SSO_CLIENT_ID and PLEIADES_SSO_CLIENT_SECRET are required with PLEIADES_SSO_ISSUER")
        return cls(
            issuer=issuer,
            client_id=client_id,
            client_secret=client_secret,
            admin_emails=parse_emails(env.get("PLEIADES_ADMIN_EMAILS")),
            required_role=(env.get("PLEIADES_SSO_REQUIRED_ROLE") or "").strip() or None,
            roles_claim=(env.get("PLEIADES_SSO_ROLES_CLAIM") or "").strip() or DEFAULT_ROLES_CLAIM,
            scope=(env.get("PLEIADES_SSO_SCOPE") or "").strip() or DEFAULT_SCOPE,
            redirect_uri=(env.get("PLEIADES_SSO_REDIRECT_URI") or "").strip() or None,
        )


def parse_emails(raw: Optional[str]) -> frozenset[str]:
    """Comma, semicolon or whitespace separated e-mails, lower-cased."""
    if not raw:
        return frozenset()
    return frozenset(item.strip().lower() for item in raw.replace(";", ",").replace("\n", ",").split(",") if item.strip())


@dataclass(frozen=True)
class Identity:
    email: str
    roles: frozenset[str]


@dataclass(frozen=True)
class _Flow:
    nonce: str
    verifier: str
    redirect_uri: str
    binding: str
    expires: float


class _Denied(Exception):
    """The person may not sign in. ``reason`` is for the audit log, never shown."""

    def __init__(self, reason: str, email: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.email = email


SessionIssuer = Callable[[str, Request], Awaitable[Response]]


def authorize(config: SsoConfig, identity: Identity) -> Optional[str]:
    """Why this identity may not enter the panel, or ``None`` when it may."""
    if identity.email not in config.admin_emails:
        return "not_an_administrator"
    if config.required_role is not None and config.required_role not in identity.roles:
        return "missing_role"
    return None


def _roles(claims: Mapping[str, Any], claim: str) -> frozenset[str]:
    value = claims.get(claim)
    if isinstance(value, str):
        return frozenset({value})
    if isinstance(value, (list, tuple)):
        return frozenset(str(item) for item in value)
    return frozenset()


class SsoService:
    """The two handlers of the sign-in flow. Keeps the pending flows in memory (single process)."""

    def __init__(
        self,
        config: SsoConfig,
        issue_session: SessionIssuer,
        *,
        audit: AuditSink = log_sink,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self._issue_session = issue_session
        self._audit = audit
        self._transport = transport
        self._clock = clock
        self._flows: dict[str, _Flow] = {}
        self._metadata: Optional[dict[str, Any]] = None
        self._metadata_expires = 0.0

    def _client(self) -> httpx.AsyncClient:
        verify = True if self._transport is not None else trust_bundle_verify()
        return httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=self._transport, verify=verify)

    # --- provider metadata ---------------------------------------------------------------

    async def _provider(self) -> dict[str, Any]:
        if self._metadata is not None and self._clock() < self._metadata_expires:
            return self._metadata
        async with self._client() as client:
            response = await client.get(f"{self.config.issuer}/.well-known/openid-configuration")
            response.raise_for_status()
            metadata = response.json()
        if metadata.get("issuer") != self.config.issuer:
            raise _Denied("issuer_mismatch")
        self._metadata, self._metadata_expires = metadata, self._clock() + METADATA_SECONDS
        return metadata

    async def _keys(self, jwks_uri: str) -> KeySet:
        async with self._client() as client:
            response = await client.get(jwks_uri)
            response.raise_for_status()
            return KeySet.import_key_set(response.json())

    # --- flows ---------------------------------------------------------------------------

    def _prune(self) -> None:
        now = self._clock()
        for state in [s for s, flow in self._flows.items() if flow.expires <= now]:
            del self._flows[state]
        while len(self._flows) >= MAX_FLOWS:
            del self._flows[next(iter(self._flows))]

    def _redirect_uri(self, request: Request) -> str:
        if self.config.redirect_uri:
            return self.config.redirect_uri
        host = request.headers.get("host") or request.url.netloc
        return f"{request.url.scheme}://{host}{CALLBACK_PATH}"

    async def login(self, request: Request) -> Response:
        try:
            provider = await self._provider()
        except (httpx.HTTPError, ValueError, _Denied) as error:
            log_verification_failure(error, self.config.issuer)
            logger.warning("sso provider unavailable at login")
            return _page(502, "The sign-in provider is unavailable. Try again later.")
        self._prune()
        state, nonce, verifier, binding = generate_token(32), generate_token(32), generate_token(64), secrets.token_urlsafe(32)
        redirect_uri = self._redirect_uri(request)
        url = prepare_grant_uri(
            provider["authorization_endpoint"],
            self.config.client_id,
            "code",
            redirect_uri=redirect_uri,
            scope=self.config.scope,
            state=state,
            nonce=nonce,
            code_challenge=create_s256_code_challenge(verifier),
            code_challenge_method="S256",
        )
        self._flows[state] = _Flow(nonce, verifier, redirect_uri, binding, self._clock() + FLOW_SECONDS)
        response = RedirectResponse(url, status_code=303)
        response.set_cookie(
            BINDING_COOKIE,
            binding,
            max_age=FLOW_SECONDS,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="lax",
            path=CALLBACK_PATH,
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    async def callback(self, request: Request) -> Response:
        origin = request.client.host if request.client else ""
        try:
            identity = await self._complete(request)
            reason = authorize(self.config, identity)
            if reason is not None:
                raise _Denied(reason, identity.email)
        except _Denied as denied:
            await self._record(denied.email, origin, "denied", reason=denied.reason)
            return self._forget(_page(403, "Access denied.", retry=denied.reason in {"not_an_administrator", "missing_role"}))
        except (httpx.HTTPError, JoseError, ValueError, KeyError) as error:
            log_verification_failure(error, self.config.issuer)
            logger.warning("sso callback failed")
            await self._record("", origin, "failure", reason="provider_error")
            return self._forget(_page(502, "The sign-in could not be completed. Try again."))
        await self._record(identity.email, origin, "success")
        return self._forget(await self._issue_session(identity.email, request))

    async def _complete(self, request: Request) -> Identity:
        params = request.query_params
        state = params.get("state", "")
        flow = self._flows.pop(state, None)
        if flow is None or flow.expires <= self._clock():
            raise _Denied("unknown_state")
        if not hmac.compare_digest(request.cookies.get(BINDING_COOKIE, ""), flow.binding):
            raise _Denied("binding_mismatch")
        if params.get("error"):
            raise _Denied("provider_refused")
        code = params.get("code", "")
        if not code:
            raise _Denied("missing_code")
        provider = await self._provider()
        token = await self._exchange(provider["token_endpoint"], code, flow)
        id_token = token.get("id_token")
        if not isinstance(id_token, str):
            raise _Denied("no_id_token")
        claims = await self._verify(id_token, provider, flow.nonce)
        email = claims.get("email")
        if not isinstance(email, str) or not email.strip():
            raise _Denied("no_email")
        email = email.strip().lower()
        if claims.get("email_verified") is False:
            raise _Denied("email_not_verified", email)
        return Identity(email, _roles(claims, self.config.roles_claim))

    async def _exchange(self, token_endpoint: str, code: str, flow: _Flow) -> Mapping[str, Any]:
        async with self._client() as client:
            response = await client.post(
                token_endpoint,
                auth=httpx.BasicAuth(quote(self.config.client_id, safe=""), quote(self.config.client_secret, safe="")),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": flow.redirect_uri,
                    "code_verifier": flow.verifier,
                },
            )
            response.raise_for_status()
            return response.json()

    async def _verify(self, id_token: str, provider: Mapping[str, Any], nonce: str) -> Mapping[str, Any]:
        decoded = jwt.decode(id_token, await self._keys(provider["jwks_uri"]), algorithms=ID_TOKEN_ALGORITHMS)
        registry = jwt.JWTClaimsRegistry(
            iss={"essential": True, "value": self.config.issuer},
            aud={"essential": True, "value": self.config.client_id},
            exp={"essential": True},
            nonce={"essential": True, "value": nonce},
        )
        registry.validate(decoded.claims)
        return decoded.claims

    def _forget(self, response: Response) -> Response:
        response.delete_cookie(BINDING_COOKIE, path=CALLBACK_PATH)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def _record(self, email: str, origin: str, result: str, **details: Any) -> None:
        logger.info("sso sign-in email=%s result=%s", email or "-", result)
        await self._audit(AuditEvent(email or "-", "sso.login", "panel", origin, result, details))


def _page(status: int, message: str, *, retry: bool = False) -> HTMLResponse:
    link = f'<p><a href="{LOGIN_PATH}">Sign in again</a></p>' if retry else ""
    body = f"<!doctype html><html><body><h1>Pleiades</h1><p>{html.escape(message)}</p>{link}</body></html>"
    return HTMLResponse(body, status_code=status)


def build_router(service: SsoService) -> APIRouter:
    router = APIRouter(tags=["pleiades"], include_in_schema=False)

    @router.get(LOGIN_PATH)
    async def login(request: Request) -> Response:
        return await service.login(request)

    @router.get(CALLBACK_PATH)
    async def callback(request: Request) -> Response:
        return await service.callback(request)

    return router


# --- panel session -----------------------------------------------------------------------


async def litellm_session_issuer(email: str, request: Request) -> Response:
    """Sign the administrator in to the panel with the gateway's own session (cookie ``token``)."""
    import litellm  # noqa: PLC0415
    from litellm.constants import LITELLM_UI_SESSION_DURATION  # noqa: PLC0415
    from litellm.proxy._types import LitellmUserRoles  # noqa: PLC0415
    from litellm.proxy.auth.login_utils import (  # noqa: PLC0415
        LoginResult,
        create_ui_token_object,
        encode_ui_session_jwt,
    )
    from litellm.proxy.management_endpoints.key_management_endpoints import generate_key_helper_fn  # noqa: PLC0415
    from litellm.proxy.management_endpoints.ui_sso import set_session_token_cookie  # noqa: PLC0415
    from litellm.proxy.proxy_server import general_settings, master_key, premium_user  # noqa: PLC0415

    key = await generate_key_helper_fn(
        llm_router=None,
        request_type="key",
        actor=None,
        key_writer=None,
        user_role=LitellmUserRoles.PROXY_ADMIN,
        duration=LITELLM_UI_SESSION_DURATION,
        key_max_budget=litellm.max_ui_session_budget,
        models=[],
        aliases={},
        config={},
        spend=0,
        user_id=email,
        user_email=email,
        team_id="litellm-dashboard",
    )
    result = LoginResult(
        user_id=email,
        key=key["token"],
        user_email=email,
        user_role=LitellmUserRoles.PROXY_ADMIN.value,
        login_method="sso",
    )
    token = encode_ui_session_jwt(
        create_ui_token_object(login_result=result, general_settings=general_settings, premium_user=premium_user),
        str(master_key),
    )
    response = RedirectResponse("/ui?login=success", status_code=303)
    set_session_token_cookie(response, request, token)
    return response


# --- blocked routes ----------------------------------------------------------------------


class PasswordLoginBlockMiddleware:
    """404 for the gateway's username and password sign-in and for the upstream panel SSO.

    ``GET /sso/key/generate``, where the dashboard sends the browser when SSO is on, goes to
    the Pleiades sign-in instead (only when SSO is configured).
    """

    def __init__(self, app: Any, *, sso_enabled: bool) -> None:
        self.app = app
        self.sso_enabled = sso_enabled

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method, path = scope.get("method", "GET").upper(), scope.get("path", "")
        if self.sso_enabled and method == "GET" and path == UPSTREAM_SSO_ENTRY:
            await RedirectResponse(LOGIN_PATH, status_code=303)(scope, receive, send)
            return
        if (method, path) in BLOCKED_ROUTES or path.startswith(UPSTREAM_SSO_PREFIX) or path == UPSTREAM_SSO_PREFIX.rstrip("/"):
            await error_response("not_found", "Not found.", chat=False)(scope, receive, send)
            return
        await self.app(scope, receive, send)

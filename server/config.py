"""Gateway configuration, read from the environment.

The v0 prototype settings live in ``server/legacy/config.py`` and are removed
together with the prototype.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping, Optional

CLIENT = "client"
WORKER = "worker"
ADMIN = "admin"
LISTENER_NAMES = (CLIENT, WORKER, ADMIN)


class ConfigError(ValueError):
    """Raised when an environment value is invalid."""


def _port(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc
    if not 1 <= value <= 65535:
        raise ConfigError(f"{name} must be between 1 and 65535")
    return value


@dataclass(frozen=True)
class GatewayConfig:
    """Listener addresses and the proxy address trusted for forwarded headers."""

    bind_host: str = "0.0.0.0"
    client_port: int = 8000
    worker_port: int = 8001
    admin_port: int = 8002
    # Only this address may set X-Forwarded-For (the Caddy container in compose).
    # Never "*": a client must not be able to choose its own origin address.
    trusted_proxy: str = "127.0.0.1"

    def __post_init__(self) -> None:
        ports = (self.client_port, self.worker_port, self.admin_port)
        if len(set(ports)) != 3:
            raise ConfigError("the client, worker and admin listener ports must be different")
        if self.trusted_proxy.strip() in ("", "*"):
            raise ConfigError("PLEIADES_TRUSTED_PROXY must be an explicit address")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "GatewayConfig":
        env = os.environ if env is None else env
        return cls(
            bind_host=env.get("PLEIADES_GATEWAY_BIND", cls.bind_host),
            client_port=_port(env, "PLEIADES_GATEWAY_CLIENT_PORT", cls.client_port),
            worker_port=_port(env, "PLEIADES_GATEWAY_WORKER_PORT", cls.worker_port),
            admin_port=_port(env, "PLEIADES_GATEWAY_ADMIN_PORT", cls.admin_port),
            trusted_proxy=env.get("PLEIADES_TRUSTED_PROXY", cls.trusted_proxy),
        )

    @property
    def listeners(self) -> dict[str, tuple[str, int]]:
        return {
            CLIENT: (self.bind_host, self.client_port),
            WORKER: (self.bind_host, self.worker_port),
            ADMIN: (self.bind_host, self.admin_port),
        }

    @property
    def port_to_listener(self) -> dict[int, str]:
        return {port: name for name, (_, port) in self.listeners.items()}

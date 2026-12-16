"""Container entry point: migrate the database, then serve the gateway.

Order matters. The gateway (Prisma) schema in ``public`` is migrated first, then
the Pleiades schema (Alembic), and only then do the three listeners start.
A migration failure ends the process with a non-zero status, so the container
restarts instead of serving against an unknown schema.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Mapping

logger = logging.getLogger("pleiades.boot")


def run_gateway_migrations() -> None:
    """Apply the gateway's Prisma migrations (the same call as the upstream migration job)."""
    from litellm_proxy_extras.utils import ProxyExtrasDBManager  # noqa: PLC0415

    ok = ProxyExtrasDBManager.run_migration_job(use_migrate=True, use_v2_resolver=True)
    if not ok:
        raise RuntimeError("gateway (Prisma) migrations failed")


def run_pleiades_migrations() -> None:
    from server.database import upgrade  # noqa: PLC0415

    upgrade()


def tls_start_problems(env: Mapping[str, str]) -> list[str]:
    """Settings that would put clear text on the network.

    Returns the names of the offending settings: ``PLEIADES_TLS`` and ``PLEIADES_ADMIN_TLS`` when the listener
    is clear text on a non-loopback ``PLEIADES_BIND``, and ``PLEIADES_ROCKET_WEB_URL`` or ``PLEIADES_SSO_ISSUER``
    when set to a clear-text URL (``http://``) of a host other than loopback. A URL that is not a clear-text
    one, or an unset one, is not a problem here.
    """
    from server.tls import clear_text_allowed, listener_policy  # noqa: PLC0415

    bind = (env.get("PLEIADES_BIND") or "127.0.0.1").strip()
    modes = {
        "PLEIADES_TLS": env.get("PLEIADES_TLS") or "files",
        "PLEIADES_ADMIN_TLS": env.get("PLEIADES_ADMIN_TLS") or "files",
    }
    problems = list(listener_policy(bind, modes))
    for name in ("PLEIADES_ROCKET_WEB_URL", "PLEIADES_SSO_ISSUER"):
        value = (env.get(name) or "").strip()
        if not value:
            continue
        if value.lower().startswith("https://") and "://" in value:
            continue
        if not clear_text_allowed(value):
            problems.append(name)
    return problems


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    problems = tls_start_problems(os.environ)
    if problems:
        logger.error("clear text is not allowed on the network, fix: %s", ", ".join(problems))
        return 2
    from server.egress import apply_offline_defaults  # noqa: PLC0415

    overridden = apply_offline_defaults(os.environ)
    if overridden:
        logger.warning("outbound connections allowed by the administrator: %s", ", ".join(overridden))
    if not os.environ.get("DATABASE_URL"):
        logger.error("DATABASE_URL is not set")
        return 1
    if not os.environ.get("PLEIADES_MASTER_KEY") and not os.environ.get("LITELLM_MASTER_KEY"):
        logger.error("PLEIADES_MASTER_KEY is not set")
        return 1
    # The gateway reads its master key from this variable.
    os.environ.setdefault("LITELLM_MASTER_KEY", os.environ.get("PLEIADES_MASTER_KEY", ""))

    logger.info("applying gateway migrations")
    run_gateway_migrations()
    logger.info("applying pleiades migrations")
    run_pleiades_migrations()

    from server.app import main as serve  # noqa: PLC0415

    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())

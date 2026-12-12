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


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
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

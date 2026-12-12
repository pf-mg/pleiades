"""Outbound connections of the gateway are off unless the administrator turns them on.

The upstream gateway contacts outside services on its own: it downloads the model price map and other
catalogs from the upstream repository, reads the upstream blog and release feed, checks passwords against
a breach database, downloads tokenizers, and can send usage telemetry. Pleiades must not open any of these
connections without an explicit decision of the administrator (docs/outbound-connections.md).

``apply_offline_defaults`` runs before the gateway package is imported. Each variable is only set when it
is absent, so an administrator who wants one of these features sets the variable in ``deploy/.env`` (for
example ``LITELLM_OFFLINE_MODE=false``) and that choice wins.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from types import MappingProxyType
from typing import Final

OFFLINE_DEFAULTS: Final = MappingProxyType(
    {
        # Bundled copies instead of fetching: price map, blog, release check, policy templates, auto-router
        # presets, Anthropic beta headers, exchange rates, Codex catalog, password breach check, tokenizers.
        "LITELLM_OFFLINE_MODE": "true",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        "LITELLM_LOCAL_BLOG_POSTS": "True",
        "LITELLM_DISABLE_LATEST_RELEASE_CHECK": "true",
        "LITELLM_LOCAL_POLICY_TEMPLATES": "true",
        "LITELLM_LOCAL_AUTOROUTER_PRESETS": "true",
        "LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS": "True",
        # Usage telemetry of the proxy and of the panel: vetoed, whatever is saved in the database.
        "LITELLM_TELEMETRY_DISABLED": "true",
        # Libraries used by the gateway.
        "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "CHECKPOINT_DISABLE": "1",
        "PRISMA_HIDE_UPDATE_MESSAGE": "1",
    }
)


def apply_offline_defaults(environ: MutableMapping[str, str]) -> tuple[str, ...]:
    """Set every missing variable of ``OFFLINE_DEFAULTS``; return the names the administrator set otherwise."""
    for name, value in OFFLINE_DEFAULTS.items():
        environ.setdefault(name, value)
    return tuple(sorted(name for name, value in OFFLINE_DEFAULTS.items() if environ[name] != value))

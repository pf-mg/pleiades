# Upstream record

This directory is a fork of [LiteLLM](https://github.com/BerriAI/litellm) (MIT License, Berri AI), imported with `git subtree`. The Python package keeps the internal name `litellm` so upstream updates stay possible.

## Imports

| Date | Upstream tag | Upstream commit | Notes |
| --- | --- | --- | --- |
| 2026-12-10 | `v1.113.2` | `ef776b97d4c4ceca1b03216800cffe9f94bb18a3` | Initial import (`git subtree add --prefix=gateway --squash`). Latest stable release at the time; `v1.113.1` was superseded. |

## Removed paths

| Path (relative to `gateway/`) | Reason |
| --- | --- |
| `litellm/enterprise/` | Licensed under the commercial "BerriAI Enterprise" license, not MIT. Must never be present in this repository. |
| `litellm/proxy/enterprise` | Symbolic link to `../enterprise`, which no longer exists. |

## Changes to upstream files

| File | Change | Reason |
| --- | --- | --- |
| `pyproject.toml` | Removed the `litellm-enterprise` dependency, its `[tool.uv.sources]` entry, and `litellm/enterprise` from `[tool.uv.workspace].members`. | The enterprise code is not part of the fork. The imports in the proxy are optional (inside `try`). |

## Notes

- The dashboard lives at `litellm/ui/litellm-dashboard/` (not `ui/` at the root).
- `uv.lock` still references `litellm-enterprise`; regenerate it when the gateway dependencies are next locked.
- Other `pyproject.toml` exclude lists still mention `litellm/enterprise`. They are harmless and kept to minimize the diff.
- Upstream symbolic links are stored as links in Git. On Windows without symlink support they check out as plain files (for example `litellm/scripts/trace_codegen/templates/pydantic_v2/types.jinja2`).

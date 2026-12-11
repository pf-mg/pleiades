# License analysis for the LiteLLM fork

Date of analysis: 2026-12-11. Version analyzed: LiteLLM v1.113.1 (commit prefix `b257ce8`), the base of Pleiades 1.0.0 (see ADR 13 in [decisions.md](decisions.md)).

**This analysis is not legal advice. It must be reviewed by legal counsel before Pleiades is published to users.**

## Summary

| Part of LiteLLM | License | What Pleiades does |
|---|---|---|
| Everything outside `litellm/enterprise/` | MIT, Copyright (c) 2023 Berri AI | Forks it. Keeps the copyright notice and the license text. |
| `litellm/enterprise/` | "BerriAI Enterprise" commercial license | Deletes it. Does not read or copy it. Removes the `litellm-enterprise` dependency. |
| Files with another SPDX header (for example Apache-2.0) | As stated in each file | Keeps the original header and credits the file in `NOTICE`. |
| Features gated by a license check (`premium_user`) inside MIT files | MIT code, but the feature is documented as Enterprise | Does not bypass or edit the checks. Does not claim those features. |

## Findings

1. **Root license.** The `LICENSE` file at the root of v1.113.1 says that the content under `litellm/enterprise/` uses the license in `litellm/enterprise/LICENSE`, and that all other content is MIT. The MIT text requires the copyright notice and the license text to stay in all copies or substantial portions. It does not grant use of the "LiteLLM" or "Berri AI" names or logos.
2. **Enterprise directory.** The license in `litellm/enterprise/` is commercial and allows production use only with a subscription. It is not part of the fork. The directory is removed in the same commit as the import, and a test (`tests/unit/test_license_boundaries.py`) fails if any file appears under `gateway/litellm/enterprise/`. The proxy imports from the `litellm-enterprise` package are inside `try` blocks, so the gateway runs without it.
3. **License-gated features.** Some features documented as Enterprise are enabled by a license check in MIT files, as discussed in [BerriAI/litellm#34241](https://github.com/BerriAI/litellm/issues/34241). Having the MIT code does not by itself give the right to use the feature without a license. Pleiades does not remove or bypass these checks. Features Pleiades needs (worker cluster, per-person quotas, audit) are built in `server/`, outside upstream files. Any edit near a `premium_user` line is recorded in `gateway/UPSTREAM.md`.
4. **Files under other licenses.** A scan of `.py` files in `litellm/` (without `enterprise/`) for `SPDX-License-Identifier` headers found one file:
   - `litellm/router_strategy/complexity_router/capability_classifier.py`: Apache-2.0, `SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES`. Its docstring says it adapts work from NVIDIA NeMo Switchyard.

   Other license files found outside `enterprise/`:
   - `litellm/deploy/terraform/provider/LICENSE`: Apache License 2.0 (the Terraform provider; Pleiades does not use it).
   - `litellm/proxy-extras/LICENSE`: the same MIT text as the root, with the same `enterprise/` carve-out.
   - `litellm/vscode-extension/LICENSE` and `litellm/ui/litellm-dashboard/src/components/chat/moyai/LICENSE.txt`: MIT, Copyright Berri AI.

   Apache-2.0 requires keeping the license text and notices and marking changes. The `NOTICE` file lists each such file with its license, and the `test_license_boundaries.py` test fails when a SPDX header is missing from the `NOTICE`. The scan is repeated at each import.
5. **Dependencies.** Python and npm packages that the gateway installs have their own licenses. They are reviewed with the dependency list of each release and are not covered by this analysis.
6. **Base images.** Container images use only Docker Official Images or Docker Hardened Images (`dhi.io`). Their licenses are those published by their providers and are reviewed when the image is pinned.

## Obligations for Pleiades

- Keep the upstream MIT `LICENSE` text and the Berri AI copyright notice in the repository and in the images.
- Credit LiteLLM and the Apache-2.0 files in `NOTICE`.
- Keep original license headers in upstream files.
- Do not use the LiteLLM name or logo as the Pleiades identity. Show them only in notices and in an "About" screen.
- Do not copy, read or restore `litellm/enterprise/`, and do not bypass license checks.
- Repeat this analysis, including the SPDX scan, at each upstream import.

## Sources

- [LICENSE of the LiteLLM repository](https://github.com/BerriAI/litellm/blob/main/LICENSE), and the copy in the v1.113.1 source archive.
- [BerriAI/litellm#34241](https://github.com/BerriAI/litellm/issues/34241), on features gated by a license key.
- SPDX headers and license files found in the v1.113.1 source archive on 2026-12-11.

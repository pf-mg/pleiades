# Updating the gateway from LiteLLM

The gateway in `gateway/` is a fork of LiteLLM, imported with `git subtree --squash`. The script `scripts/update-gateway` brings a new upstream tag in. `gateway/UPSTREAM.md` records every import, removed path and change to an upstream file. The license analysis is in [license.md](license.md).

## When to check

- Check for a new stable tag once a week, and the same day a security advisory for LiteLLM appears.
- `python scripts/update-gateway --check` compares the imported tag with the latest stable upstream tag (format `vX.Y.Z`; dev, rc and nightly tags are ignored). It exits with 10 when a newer tag exists.
- Import a new tag within one week of its release, or right away for a security fix. A release is imported only when the image scan finds no critical, high or medium vulnerability that has a published fix.

## Process

1. Start from a clean `main` (no uncommitted changes to tracked files).
2. Rehearse: `python scripts/update-gateway vX.Y.Z --dry-run`. It checks the tag exists upstream and that the re-apply step works. It changes nothing.
3. Run: `python scripts/update-gateway vX.Y.Z --image <image>`. Use the Python from `.venv` on Windows (`.venv\Scripts\python.exe`) or Linux (`.venv/bin/python`). The script works in Git Bash, PowerShell and Linux shells. Each git call uses `-c core.longpaths=true`, so no global git setting changes.
4. The script then:
   - runs `git subtree pull --prefix=gateway --squash` for the tag;
   - deletes `litellm/enterprise/` and the `litellm/proxy/enterprise` link, without reading them;
   - re-applies the recorded `pyproject.toml` change (removes `litellm-enterprise`, its `[tool.uv.sources]` entry and the workspace member);
   - adds a row to the Imports table of `gateway/UPSTREAM.md` and commits;
   - runs `gateway/tests/test_litellm` (change it with `--gateway-tests`), `tests/`, `scripts/scan-neutrality.py`, `scripts/scan-secrets.py` and a vulnerability scan of the image (`trivy`, or `docker scout` when trivy is missing). Without `--image` the scan is reported as SKIPPED; add `--require-scan` to make that a failure.
5. Read the summary. Any `FAILED` line blocks the release. `tests/unit/test_license_boundaries.py` fails when enterprise files return, when a new non-MIT SPDX header is missing from `NOTICE`, or when a `premium_user` line changed without a record in `UPSTREAM.md`.
6. Review by hand what the script cannot do: other rows in the "Changes to upstream files" table of `UPSTREAM.md` (re-apply them if the merge dropped them), new files with other licenses (add to `NOTICE`), and the `uv.lock` entry for `litellm-enterprise`.
7. Push after the checks pass. The script commits locally and never pushes.

## When the merge conflicts

The script stops with the git message. Resolve the conflicts in `gateway/`, keep the Pleiades changes recorded in `UPSTREAM.md`, run `git commit`, then repeat the remaining steps by hand (delete enterprise paths, re-apply, update `UPSTREAM.md`, run the checks). To give up, run `git merge --abort`.

## Rules

- Never open, read or copy files from `litellm/enterprise/`.
- Do not bypass or edit `premium_user` checks. Record any edit near them in `UPSTREAM.md`.
- Keep Pleiades behavior in `server/`. Edit upstream files only when no extension point exists, and record each edit.

# Public neutrality

This guide describes how the repository is kept free of institutional references so it can be opened to the public. Source spec: `.kiro/specs/public-neutrality/`.

## The rule

No tracked file, file path or published history may contain institutional terms: names, acronyms, crests, domains, URLs, IPs, hostnames, realms, tenant IDs, client IDs, client secrets or institutional e-mail addresses of any organization.

This document, the reports and the scanner messages do not quote any real term either. Occurrences are identified only by file and line.

Brand rule: the visual identity carries no insignia or institutional marks of third parties (see [brand/README.md](brand/README.md)).

## The local terms list (Terms_File)

The list lives **outside Git**, on the maintainer's machine. It is never committed. Keep it out of the repository tree; if you must place it inside, it has to be covered by `.gitignore` (the repository ignores `.neutrality/` and `.neutrality-terms.local`).

The same list and format are shared with the `rocket` repository, so both repositories use the same path.

The scanner looks for the list in this order:

1. The `NEUTRALITY_TERMS_FILE` environment variable, holding the file path.
2. The default path `~/.neutrality/terms.txt` (on Windows, `%USERPROFILE%\.neutrality\terms.txt`), if the file exists.
3. Neither: the scanner runs only the generic checks and prints a warning that the result is partial.

```powershell
# Windows (PowerShell)
$env:NEUTRALITY_TERMS_FILE = "$HOME\.neutrality\terms.txt"
```

```bash
# Linux / macOS
export NEUTRALITY_TERMS_FILE="$HOME/.neutrality/terms.txt"
```

If `NEUTRALITY_TERMS_FILE` is set but the file is missing, unreadable or has no terms, the scanner stops with exit code 2. The message never echoes file contents.

### List format

- One term per line, as literal text (no regular expressions).
- Lines starting with `#` are comments and are ignored.
- Blank lines are ignored.
- Matching ignores case and diacritics (accented and unaccented spellings are the same term).
- Each term is matched against file contents and against file paths.

`scripts/neutrality-terms.example.txt` shows the format with placeholders. Copy it outside the repository and replace the placeholders with the real terms.

## Running the scanner

From the repository root:

```bash
python scripts/scan-neutrality.py
```

`scripts/test.sh` runs it after the test suite. The scanner reads the files listed by `git ls-files`, skips binary files, and also checks file paths.

| Flag | Effect |
|------|--------|
| `--list-binaries` | Also list the paths of skipped binary files. |
| `--inventory [OUT]` | Write a neutralization inventory as JSON. The default is `~/.neutrality/inventory.json`. A path inside the repository is refused. |
| `--commit-message FILE` | Also scan a commit message file. |
| `--tree REF` | Scan the tree of a commit instead of the working tree. |

Exit codes:

| Code | Meaning |
|------|---------|
| 0 | No findings. |
| 1 | At least one finding. |
| 2 | Configuration error (for example an unreadable terms file). |

### Generic checks

These do not depend on the list and always run:

- private IPv4 addresses (the three RFC 1918 ranges);
- domains ending in `.gov` or `.gov.<country code>`;
- e-mail addresses.

### Reading the output

The output never shows the term or the line content. Each finding is printed as:

```
<path>:<line>: <label>
<path>: <label>
```

`<label>` is `term` or `path-term` for the list, or `private-ip`, `gov-domain`, `email` for the generic checks. A match on a file path has no line number. A final `summary:` line goes to stderr with the file, finding, skipped-binary and missing-file counts.

## Legacy environment fallback

Some settings were renamed to neutral names. The old (legacy) variable names are not versioned anywhere. The server maps each new name to its legacy name through a local file, `~/.neutrality/legacy-env.json`, kept outside Git:

```json
{ "NEW_VARIABLE_NAME": "OLD_VARIABLE_NAME" }
```

Behavior of `read_setting` in `pleiades-server/app/config.py`:

- The new variable always wins when it is set.
- If only the legacy variable is set, its value is used and a deprecation warning is logged. The warning names only the new variable.
- If the mapping file is missing, unreadable or not a flat JSON object of strings, there is no fallback.

Migrate deployments to the new names, then the fallback and the file are no longer needed.

## Handling findings

1. Read the output and open each `<path>:<line>`.
2. Replace the text with a neutral wording or a documented placeholder, keeping the meaning of the rule. Use generic example names, reserved example domains and documentation addresses.
3. Run the scanner again until it exits with 0. Do not commit with pending findings.
4. For whole files that only carry institutional content, propose removal with `--inventory`; entries marked `delete-file` need explicit approval.
5. If a real credential was found, revoke and rotate it (see [credential-rotation.md](credential-rotation.md)), whatever is done with the history.

Do not paste a real term into an issue, a commit message, a log or a test. Tests use synthetic terms only. The brand tests read real terms from `NEUTRALITY_TERMS_FILE` and are skipped, with a reason, when it is not set.

## History

Removing a term from the working tree does not remove it from Git history. Terms removed from the tree remain in the private history, in clones and in forks. Publishing a clean repository is a separate step: it is not done by the neutralization commits, and it needs explicit confirmation when it happens. Do not make the current repository public.

## Optional pre-commit hook

The repository does not install a hook. To run the scanner before each commit, add this to `.git/hooks/pre-commit` (it is local and not versioned):

```bash
#!/usr/bin/env bash
python scripts/scan-neutrality.py
```

To also scan the commit message, add a `commit-msg` hook that runs `python scripts/scan-neutrality.py --commit-message "$1"`.

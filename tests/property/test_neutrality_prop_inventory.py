"""The inventory does not leak terms and
marks whole-file deletions for approval.

"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

from neutrality_support import FILLER_ALPHABET, TERM_ALPHABET, run_scanner, sn, workspace, write_terms

SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

term = st.text(alphabet=TERM_ALPHABET, min_size=3, max_size=10).map(lambda s: "zq" + s)
# Paths never contain "zq", so no term can appear through a path.
segment = st.text(alphabet="abcdefghij_-.", min_size=1, max_size=8)
path = st.lists(segment, min_size=1, max_size=3).map("/".join)
names = st.sampled_from([".env.example", "prompt-v0.md", "settings.env", "readme.md", "code.py"])
any_path = st.one_of(path, names, names.map(lambda n: f"docs/{n}"))
label = st.sampled_from(
    [sn.LABEL_TERM, sn.LABEL_PATH_TERM, sn.LABEL_PRIVATE_IP, sn.LABEL_GOV_DOMAIN, sn.LABEL_EMAIL]
)
finding = st.builds(sn.Finding, any_path, st.one_of(st.none(), st.integers(1, 500)), label)


@SETTINGS
@given(st.lists(finding, max_size=15), st.lists(term, min_size=1, max_size=3))
def test_inventory_has_no_terms_and_marks_every_deletion(findings, terms):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        out = Path(tmp) / "nested" / "inventory.json"
        sn.write_inventory(out, findings)
        raw = out.read_text(encoding="utf-8")
    entries = json.loads(raw)
    assert len(entries) == len(findings)
    for term_text in terms:
        assert term_text not in raw.lower()
    for entry, source in zip(entries, findings):
        assert set(entry) == {"path", "line", "action", "needs_approval"}
        assert entry["path"] == source.path and entry["line"] == source.line
        assert entry["action"] in sn.INVENTORY_ACTIONS
        assert entry["needs_approval"] == (entry["action"] == "delete-file")
        if source.label == sn.LABEL_PATH_TERM:
            assert entry["action"] == "delete-file" and entry["needs_approval"] is True


@SETTINGS
@given(term, st.text(alphabet=FILLER_ALPHABET, max_size=20))
def test_cli_inventory_from_real_scan_contains_no_term(secret, filler):
    files = {"docs/prompt-v0.md": f"{filler} {secret} {filler}\n", "src/code.py": f"# {secret}\n"}
    with workspace(files, git=False) as ws:
        out = ws.root / "outside" / "inventory.json"
        code, _stdout, _stderr = run_scanner(ws, ["--inventory", str(out)], terms_file=write_terms(ws, [secret]))
        raw = out.read_text(encoding="utf-8")
    assert code == 1
    assert secret not in raw.lower()
    entries = json.loads(raw)
    assert {(e["path"], e["line"], e["action"]) for e in entries} == {
        ("docs/prompt-v0.md", 1, "delete-file"),
        ("src/code.py", 1, "rewrite"),
    }
    assert all(e["needs_approval"] == (e["action"] == "delete-file") for e in entries)

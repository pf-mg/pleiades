"""Ignored lines in the Terms_File.

"""

from __future__ import annotations

import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

from neutrality_support import sn

SETTINGS = settings(max_examples=40, deadline=None)

# Terms never start with "#" and are never blank after stripping.
term_text = st.text(alphabet="abcXYZáéçã 0123-_.", min_size=1, max_size=15).filter(
    lambda s: s.strip() and not s.strip().startswith("#")
)
blank_line = st.text(alphabet=" \t", max_size=4)
comment_line = st.builds(lambda pad, body: pad + "#" + body, st.text(alphabet=" \t", max_size=3), st.text(alphabet="abc é#", max_size=12))
entry = st.one_of(
    term_text.map(lambda t: ("term", t)),
    blank_line.map(lambda t: ("ignored", t)),
    comment_line.map(lambda t: ("ignored", t)),
)


def _load(lines: list[str]) -> list[str]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "terms.txt"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return sn.load_terms(path)


@SETTINGS
@given(st.lists(entry, max_size=25))
def test_only_non_ignored_lines_become_terms(entries):
    expected = [sn.normalize(text.strip()) for kind, text in entries if kind == "term"]
    mixed = _load([text for _, text in entries])
    assert mixed == expected
    # Same result as a file without the ignored lines.
    assert mixed == _load([text for kind, text in entries if kind == "term"])


@SETTINGS
@given(st.lists(entry, max_size=15), st.lists(term_text, max_size=5))
def test_scan_result_is_unchanged_by_ignored_lines(entries, haystack):
    terms_clean = _load([t for k, t in entries if k == "term"])
    terms_mixed = _load([t for _, t in entries])
    assert sn.scan_text(haystack, terms_mixed) == sn.scan_text(haystack, terms_clean)

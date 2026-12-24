"""Property 22: CSV export escaping is injection-safe and lossless.

*For any* cell string, ``csv_escape`` prefixes an apostrophe when the text starts with ``=``, ``+``, ``-``, ``@``, a tab
or a carriage return, quotes the cell when it has a comma, a quote or a line break (quotes doubled), and otherwise
returns it unchanged. Reading the produced field with a CSV parser gives the original text back, apart from the
documented apostrophe.

**Validates: Requirements 15.6**
"""

from __future__ import annotations

import csv
import io

from hypothesis import given, settings, strategies as st

from server.admin.usage_query import FORMULA_PREFIXES, build_export_rows, csv_escape

TRIGGERS = ("=", "+", "-", "@", "\t", "\r")
_cells = st.one_of(
    st.text(max_size=40),
    st.builds(lambda head, tail: head + tail, st.sampled_from(TRIGGERS + (",", '"', "\n", " ", "'")), st.text(max_size=20)),
)


def _decode(field: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(field, newline="")))


@settings(max_examples=300, deadline=None)
@given(_cells)
def test_escape_is_injection_safe_and_lossless(cell):
    out = csv_escape(cell)
    guarded = "'" + cell if cell.startswith(TRIGGERS) else cell
    needs_quotes = any(ch in guarded for ch in (",", '"', "\n", "\r"))

    # Shape: quoted exactly when needed, with embedded quotes doubled.
    if needs_quotes:
        assert out == '"' + guarded.replace('"', '""') + '"'
    else:
        assert out == guarded

    # Injection-safe: no spreadsheet reads the field as a formula.
    assert not out.startswith(TRIGGERS)
    decoded = _decode(out)[0][0] if cell or needs_quotes else ""
    assert not decoded.startswith(TRIGGERS)

    # Lossless: the parser recovers the text; the only difference is the guard apostrophe.
    rows = _decode(out)
    if out == "":
        assert cell == ""
    else:
        assert rows == [[guarded]]
        assert rows[0][0] == ("'" + cell if cell.startswith(FORMULA_PREFIXES) else cell)


@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(_cells, _cells, _cells), max_size=6))
def test_a_row_of_hostile_cells_stays_one_record_with_the_same_columns(triples):
    from datetime import date

    rows = [
        {"user_id": u, "email": e, "day": date(2030, 1, 2), "model": m, "requests": 1, "input_tokens": 2, "output_tokens": 3, "weighted_tokens": 4.5}
        for u, e, m in triples
    ]
    lines = build_export_rows(rows)
    parsed = _decode("".join(lines))
    assert len(parsed) == len(rows) + 1
    assert all(len(r) == 8 for r in parsed)
    for (u, e, m), record in zip(triples, parsed[1:]):
        for original, field in ((u, record[0]), (e, record[1]), (m, record[3])):
            assert field == ("'" + original if original.startswith(TRIGGERS) else original)

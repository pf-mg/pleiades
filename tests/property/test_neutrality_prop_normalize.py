"""Normalization is idempotent and
insensitive to case and diacritics.

"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from neutrality_support import sn

SETTINGS = settings(max_examples=100, deadline=None)

LATIN = "abcdefghijklmnopqrstuvwxyz"
ACCENTED = {"a": "áàâãä", "e": "éèêë", "i": "íìîï", "o": "óòôõö", "u": "úùûü", "c": "ç", "n": "ñ"}


@SETTINGS
@given(st.text())
def test_normalize_is_idempotent(text):
    once = sn.normalize(text)
    assert sn.normalize(once) == once


@st.composite
def _spellings(draw):
    """A base word and a respelling with random case and accents."""
    base = draw(st.text(alphabet=LATIN, min_size=1, max_size=20))
    other = []
    for char in base:
        if char in ACCENTED and draw(st.booleans()):
            char = draw(st.sampled_from(ACCENTED[char]))
        other.append(char.upper() if draw(st.booleans()) else char)
    return base, "".join(other)


@SETTINGS
@given(_spellings())
def test_normalize_ignores_case_and_diacritics(pair):
    base, respelled = pair
    assert sn.normalize(respelled) == sn.normalize(base) == base


@SETTINGS
@given(_spellings(), st.text(alphabet="abc 123.,-", max_size=10), st.text(alphabet="abc 123.,-", max_size=10))
def test_term_is_found_inside_text_in_any_spelling(pair, before, after):
    term, respelled = pair
    assert sn.scan_text([before + respelled + after], [term]) == [1]
    assert sn.scan_text([before + term + after], [respelled]) == [1]

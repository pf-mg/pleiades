"""Term detection determines the exit code.


Synthetic files and terms in a temporary Git repository. The expectation is
computed from what the test injected, not from the scanner.
"""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings, strategies as st

from neutrality_support import (
    FILLER_ALPHABET,
    TERM_ALPHABET,
    run_scanner,
    variant,
    workspace,
    write_terms,
)

SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

term = st.text(alphabet=TERM_ALPHABET, min_size=3, max_size=10).map(lambda s: "zq" + s)
filler_line = st.text(alphabet=FILLER_ALPHABET, max_size=30)
spelling = st.lists(st.sampled_from(["plain", "upper", "accent"]), min_size=1, max_size=4)


@st.composite
def scenario(draw):
    terms = draw(st.lists(term, min_size=1, max_size=4, unique=True))
    files = {}
    expect_violation = False
    for index in range(draw(st.integers(0, 4))):
        lines = draw(st.lists(filler_line, max_size=5))
        if lines and draw(st.booleans()):
            at = draw(st.integers(0, len(lines) - 1))
            hit = variant(draw(st.sampled_from(terms)), draw(spelling))
            lines[at] = f"{lines[at]} {hit} {lines[at]}"
            expect_violation = True
        name = f"f{index}"
        if draw(st.booleans()):
            # A term in the path only (the content stays clean).
            name += "_" + draw(st.sampled_from(terms))
            expect_violation = True
        files[f"d/{name}.txt"] = "\n".join(lines) + "\n"
    return terms, files, expect_violation


@SETTINGS
@given(scenario())
def test_exit_code_is_one_iff_a_term_is_in_content_or_path(case):
    terms, files, expect_violation = case
    with workspace(files, git=False) as ws:
        code, out, _err = run_scanner(ws, terms_file=write_terms(ws, terms))
    assert code == (1 if expect_violation else 0)
    assert bool(out.strip()) == expect_violation


@SETTINGS
@given(
    st.lists(term, min_size=1, max_size=3, unique=True),
    st.sampled_from(
        [
            ("private-ip", lambda: ".".join(["10", "1", "2", "3"])),
            ("gov-domain", lambda: "host." + "gov" + ".xx"),
            ("email", lambda: "user" + "@" + "example" + ".org"),
        ]
    ),
    st.lists(filler_line, max_size=3),
)
def test_generic_check_alone_forces_exit_one(terms, generic, lines):
    label, make = generic
    files = {"a.txt": "\n".join([*lines, f"x {make()} y"]) + "\n"}
    with workspace(files, git=False) as ws:
        code, out, _err = run_scanner(ws, terms_file=write_terms(ws, terms))
    assert code == 1
    assert f"a.txt:{len(lines) + 1}: {label}" in out.splitlines()

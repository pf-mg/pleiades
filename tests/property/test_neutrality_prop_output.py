"""The output never reveals the term
nor the matched line.

"""

from __future__ import annotations

import re

from hypothesis import HealthCheck, given, settings, strategies as st

from neutrality_support import (
    FILLER_ALPHABET,
    TERM_ALPHABET,
    run_scanner,
    sn,
    variant,
    workspace,
    write_terms,
)

SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

term = st.text(alphabet=TERM_ALPHABET, min_size=3, max_size=10).map(lambda s: "zq" + s)
# A distinctive, hit-free marker that identifies the matched line in the output.
marker = st.text(alphabet="0123456789", min_size=6, max_size=12)
spelling = st.lists(st.sampled_from(["plain", "upper", "accent"]), min_size=1, max_size=4)

LINE_FORMAT = re.compile(r"^(?P<path>[^:]+)(?::(?P<line>\d+))?: (?P<label>[a-z-]+)$")


@SETTINGS
@given(term, marker, spelling, st.booleans())
def test_findings_have_path_line_label_and_no_term_or_line_text(secret, tag, spell, path_hit):
    hit = variant(secret, spell)
    line_text = f"{tag} {hit} {tag}"
    name = f"{secret}_x.txt" if path_hit else "clean.txt"
    files = {"src/body.txt": f"first\n{line_text}\n", f"src/{name}": "nothing here\n"}
    with workspace(files, git=False) as ws:
        code, out, err = run_scanner(ws, terms_file=write_terms(ws, [secret]))
    assert code == 1
    findings = out.splitlines()
    assert findings, "expected at least the content finding"
    for text in findings:
        match = LINE_FORMAT.match(text)
        assert match, text
        if match["label"] != sn.LABEL_PATH_TERM:  # a path match necessarily names the path
            assert secret not in text.lower() and hit.lower() not in text.lower()
    assert "src/body.txt:2: term" in findings
    for stream in (out, err):
        assert tag not in stream
        assert line_text not in stream
    # Content findings never carry the term. Path findings report the path only.
    assert secret not in err


@SETTINGS
@given(term, st.lists(st.text(alphabet=FILLER_ALPHABET, max_size=20), max_size=3))
def test_config_errors_do_not_echo_file_contents(secret, lines):
    files = {"a.txt": "\n".join(lines) + "\n"}
    with workspace(files, git=False) as ws:
        # Invalid UTF-8 after the term: the terms file is unreadable.
        ws.terms_file.write_bytes(secret.encode() + b"\n\xff\xfe\n")
        code_bad, out_bad, err_bad = run_scanner(ws, terms_file=ws.terms_file)
        # Only comments and blanks: no terms.
        ws.terms_file.write_text(f"# {secret}\n\n", encoding="utf-8")
        code_empty, out_empty, err_empty = run_scanner(ws, terms_file=ws.terms_file)
    for code, out, err in ((code_bad, out_bad, err_bad), (code_empty, out_empty, err_empty)):
        assert code == 2
        assert secret not in out + err

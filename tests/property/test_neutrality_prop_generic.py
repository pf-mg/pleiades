"""Generic_Checks run without a Terms_File.


Sensitive-looking values are built at run time so this file stays clean for the
scanner itself.
"""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings, strategies as st

from neutrality_support import FILLER_ALPHABET, run_scanner, workspace

SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

octet = st.integers(0, 255)
ip_value = st.one_of(
    st.tuples(octet, octet, octet).map(lambda t: ".".join(map(str, (10, *t)))),
    st.tuples(st.integers(16, 31), octet, octet).map(lambda t: ".".join(map(str, (172, *t)))),
    st.tuples(octet, octet).map(lambda t: ".".join(map(str, (192, 168, *t)))),
)
label_text = st.text(alphabet="abcdefghij", min_size=1, max_size=8)
gov_value = st.builds(lambda host, cc: f"{host}.gov.{cc}", label_text, st.sampled_from(["xx", "yy", "zz"]))
email_value = st.builds(lambda user, host: user + "@" + host + ".org", label_text, label_text)

cases = st.one_of(
    ip_value.map(lambda v: ("private-ip", v)),
    gov_value.map(lambda v: ("gov-domain", v)),
    email_value.map(lambda v: ("email", v)),
)
filler = st.text(alphabet=FILLER_ALPHABET, max_size=20)


@SETTINGS
@given(cases, st.lists(filler, max_size=3), filler, filler)
def test_generic_finding_without_terms_file_and_warning(case, before, left, right):
    label, value = case
    lines = [*before, f"{left} {value} {right}"]
    with workspace({"notes/a.txt": "\n".join(lines) + "\n"}, git=False) as ws:
        code, out, err = run_scanner(ws)  # no Terms_File anywhere
    assert code == 1
    assert f"notes/a.txt:{len(lines)}: {label}" in out.splitlines()
    assert "warning:" in err and "no terms file" in err
    assert value not in out + err


@SETTINGS
@given(st.lists(filler, max_size=5))
def test_clean_files_without_terms_file_exit_zero_with_warning(lines):
    with workspace({"notes/a.txt": "\n".join(lines) + "\n"}, git=False) as ws:
        code, out, err = run_scanner(ws)
    assert code == 0
    assert out == ""
    assert "warning:" in err

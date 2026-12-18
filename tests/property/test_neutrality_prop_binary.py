"""Binaries are ignored and counted.

"""

from __future__ import annotations

import re

from hypothesis import HealthCheck, assume, given, settings, strategies as st

from neutrality_support import TERM_ALPHABET, run_scanner, workspace, write_terms

SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])

term = st.text(alphabet=TERM_ALPHABET, min_size=3, max_size=10).map(lambda s: "zq" + s)


@st.composite
def binary_blob(draw, secret: str):
    """Bytes that are binary (NUL byte or invalid UTF-8) with the term embedded."""
    head, tail = draw(st.binary(max_size=20)), draw(st.binary(max_size=20))
    breaker = draw(st.sampled_from([b"\x00", b"\xff\xfe", b"\x80"]))
    blob = head + breaker + secret.encode() + tail
    # A lone breaker can join neighbouring bytes into valid UTF-8 (b"\xc2" + b"\x80"
    # is U+0080), which is text, not binary. Keep only real binaries.
    assume(b"\x00" in blob or not _is_utf8(blob))
    return blob


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


@st.composite
def scenario(draw):
    secret = draw(term)
    blobs = draw(st.lists(binary_blob(secret), min_size=1, max_size=4))
    clean_count = draw(st.integers(0, 3))
    return secret, blobs, clean_count


@SETTINGS
@given(scenario())
def test_binaries_with_terms_are_not_reported_but_counted(case):
    secret, blobs, clean_count = case
    files = {f"bin/b{i}.dat": blob for i, blob in enumerate(blobs)}
    files.update({f"txt/t{i}.txt": "plain words\n" for i in range(clean_count)})
    with workspace(files, git=False) as ws:
        code, out, err = run_scanner(ws, ["--list-binaries"], terms_file=write_terms(ws, [secret]))
    assert code == 0
    lines = out.splitlines()
    assert [ln for ln in lines if not ln.startswith("binary: ")] == []
    assert sorted(lines) == sorted(f"binary: bin/b{i}.dat" for i in range(len(blobs)))
    assert f"binaries_skipped={len(blobs)}" in err
    assert re.search(rf"files={len(blobs) + clean_count} ", err)

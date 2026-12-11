"""Whole-word term matching used for upstream code under gateway/."""
import importlib.util
import sys
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location("scan_neutrality_ww", Path(__file__).resolve().parents[2] / "scripts" / "scan-neutrality.py")
sn = importlib.util.module_from_spec(_SPEC)
sys.modules["scan_neutrality_ww"] = sn
_SPEC.loader.exec_module(sn)

TERMS = ["acme"]


def test_substring_mode_matches_inside_words():
    assert sn.scan_text(["xxacmexx"], TERMS) == [1]


def test_whole_word_mode_ignores_hashes_and_base64():
    lines = ["h1:9fAcmeQ2", "sig: AY8+acme/KGW", "deadbeefacme01"]
    assert sn.scan_text(lines, TERMS, whole_words=True) == []


def test_whole_word_mode_still_finds_real_text():
    assert sn.scan_text(["Built for ACME users.", "(acme)"], TERMS, whole_words=True) == [1, 2]


def test_upstream_files_get_only_term_checks():
    # Built at run time so this file itself stays clean for the scanner.
    data = ("contact: someone" + "@" + "example.org at " + ".".join(["10", "0", "0", "1"]) + "\n").encode()
    assert sn.scan_content("gateway/tests/x.py", data, TERMS) == []
    assert {f.label for f in sn.scan_content("server/x.py", data, TERMS)} >= {sn.LABEL_EMAIL, sn.LABEL_PRIVATE_IP}

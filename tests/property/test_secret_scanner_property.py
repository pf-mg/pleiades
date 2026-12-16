"""Secret scanner rules.


The scanner reports ``secret:private-key`` exactly when the content has a PEM
private key header, and ``secret:cert-file`` exactly when the path ends with a
certificate or key extension. Neither rule has an allowlist.

PEM headers are built from pieces so this file never matches the scanner.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from hypothesis import given, settings, strategies as st

_SPEC = importlib.util.spec_from_file_location(
    "scan_secrets", Path(__file__).resolve().parents[2] / "scripts" / "scan-secrets.py"
)
scan_secrets = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(scan_secrets)

DASHES = "-" * 5
EXTENSIONS = (".key", ".pem", ".crt", ".cer", ".p12", ".pfx", ".csr")

# Filler has no dash, so it can never form or break a header by itself.
filler = st.text(alphabet=st.characters(blacklist_characters="-\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029", blacklist_categories=("Cs",)), max_size=30)
algorithms = st.sampled_from(["", "RSA ", "EC ", "DSA ", "ENCRYPTED ", "OPENSSH ", "PGP "])


def header(algorithm: str) -> str:
    return f"{DASHES}BEGIN {algorithm}PRIVATE KEY{DASHES}"


near_misses = st.sampled_from(
    [
        f"{'-' * 4}BEGIN PRIVATE KEY{DASHES}",
        f"{DASHES}BEGIN PUBLIC KEY{DASHES}",
        f"{DASHES}BEGIN CERTIFICATE{DASHES}",
        f"{DASHES}begin private key{DASHES}",
        f"{DASHES}END PRIVATE KEY{DASHES}",
    ]
)

lines = st.one_of(
    filler,
    near_misses,
    st.builds(lambda a, p, s: p + header(a) + s, algorithms, filler, filler),
)


def has_header(text: str) -> bool:
    return any(DASHES + "BEGIN " in ln and "PRIVATE KEY" + DASHES in ln and _ref(ln) for ln in text.splitlines())


def _ref(line: str) -> bool:
    """Independent reference: some algorithm words, then PRIVATE KEY, between dash runs."""
    start = line.find(DASHES + "BEGIN ")
    while start != -1:
        rest = line[start + len(DASHES) + len("BEGIN "):]
        end = rest.find("PRIVATE KEY" + DASHES)
        if end != -1:
            words = rest[:end]
            if words == "" or (words.endswith(" ") and all(w.isalnum() and w.upper() == w for w in words.split())):
                return True
        start = line.find(DASHES + "BEGIN ", start + 1)
    return False


@settings(max_examples=100, deadline=None)
@given(st.lists(lines, max_size=8), st.sampled_from(["\n", "\r\n"]))
def test_private_key_rule_matches_exactly_pem_headers(content_lines, eol):
    text = eol.join(content_lines)
    reported = any(label == scan_secrets.PRIVATE_KEY_LABEL for _, label in scan_secrets.scan_text(text))
    assert reported == has_header(text)


@settings(max_examples=100, deadline=None)
@given(
    st.lists(filler.filter(lambda s: s.strip() == s), max_size=3),
    st.sampled_from(EXTENSIONS),
    st.booleans(),
    st.booleans(),
)
def test_cert_file_rule_by_extension(parts, ext, upper, backslash):
    stem = "/".join(p.replace("/", "_") or "a" for p in parts) or "a"
    name = stem + (ext.upper() if upper else ext)
    path = name.replace("/", "\\") if backslash else name
    assert scan_secrets.is_cert_file(path)
    assert not scan_secrets.is_cert_file(path + ".txt")
    assert not scan_secrets.is_cert_file(stem + ext.replace(".", "_"))


@settings(max_examples=100, deadline=None)
@given(st.text(max_size=40).filter(lambda s: not s.lower().endswith(EXTENSIONS)))
def test_other_paths_are_not_cert_files(path):
    assert not scan_secrets.is_cert_file(path)


def test_rules_have_no_allowlist():
    assert not hasattr(scan_secrets, "ALLOWLIST")
    # A header on a vendored path is still reported: scan_text takes no path or allowlist.
    assert scan_secrets.scan_text(header("RSA ")) == [(1, scan_secrets.PRIVATE_KEY_LABEL)]


# --- secret:private-ip, vendored exemption and local patterns -------------------

octet = st.integers(min_value=0, max_value=255)
private_ips = st.one_of(
    st.tuples(st.just(10), octet, octet, octet),
    st.tuples(st.just(172), st.integers(16, 31), octet, octet),
    st.tuples(st.just(192), st.just(168), octet, octet),
).map(lambda t: ".".join(map(str, t)))
public_ips = st.one_of(
    st.tuples(st.just(172), st.one_of(st.integers(0, 15), st.integers(32, 255)), octet, octet),
    st.tuples(st.just(11), octet, octet, octet),
    st.tuples(st.just(192), st.integers(0, 167), octet, octet),
    st.tuples(st.sampled_from([192, 198, 203]), st.sampled_from([0, 51, 113]), st.sampled_from([2, 100, 0]), octet),
).map(lambda t: ".".join(map(str, t)))
labels = lambda text: [label for _, label in scan_secrets.scan_text(text)]  # noqa: E731


@settings(max_examples=100, deadline=None)
@given(private_ips, filler, filler)
def test_private_ip_is_reported(ip, before, after):
    # A digit or dot next to the address would make it a different token.
    text = f"{before} {ip} {after}"
    assert scan_secrets.PRIVATE_IP_LABEL in labels(text)


@settings(max_examples=100, deadline=None)
@given(public_ips)
def test_public_and_reserved_ips_are_not_reported(ip):
    assert scan_secrets.PRIVATE_IP_LABEL not in labels(f"host={ip}")


def test_private_ip_edge_cases():
    assert "secret:private-ip" == scan_secrets.PRIVATE_IP_LABEL
    assert labels("x 10." + "300.1.1") == []  # invalid octet
    assert labels("v1.10.2.3.4") == []  # part of a longer dotted number
    assert labels("192.0.2.10 198.51.100.7 203.0.113.9") == []  # reserved example ranges
    assert labels("172." + "15.0.1 172." + "32.0.1") == []
    assert labels("172." + "16.0.1") == ["secret:private-ip"]


def test_vendored_exemption_is_limited_to_three_labels_under_gateway():
    exempt = scan_secrets.is_vendored_exempt
    assert exempt("gateway/litellm/x.py", scan_secrets.PRIVATE_KEY_LABEL)
    assert exempt("gateway\\litellm\\k.pem", scan_secrets.CERT_FILE_LABEL)
    assert exempt("gateway/litellm/x.py", scan_secrets.PRIVATE_IP_LABEL)
    assert not exempt("gateway/litellm/x.py", scan_secrets.LOCAL_PATTERN_LABEL)
    assert not exempt("server/x.py", scan_secrets.PRIVATE_KEY_LABEL)
    assert not exempt("server/x.py", scan_secrets.PRIVATE_IP_LABEL)
    assert not exempt("deploy/gateway/x.pem", scan_secrets.CERT_FILE_LABEL)
    assert not exempt("gateway-extra/x.pem", scan_secrets.CERT_FILE_LABEL)


def test_local_patterns_loaded_only_when_file_exists(tmp_path):
    assert scan_secrets.load_local_patterns(tmp_path) == []
    (tmp_path / ".scan-local.txt").write_text(
        "# comment\n\nfoo\\.bar\\.example\n[unclosed\n", encoding="utf-8"
    )
    patterns = scan_secrets.load_local_patterns(tmp_path)
    assert len(patterns) == 2
    assert labels_with(patterns, "see FOO.bar.example here") == [scan_secrets.LOCAL_PATTERN_LABEL]
    assert labels_with(patterns, "a [unclosed literal") == [scan_secrets.LOCAL_PATTERN_LABEL]
    assert labels_with(patterns, "nothing here") == []
    assert labels_with(patterns, "# comment") == []


def labels_with(patterns, text):
    return [label for _, label in scan_secrets.scan_text(text, patterns)]


def test_example_local_file_has_only_comments():
    path = Path(__file__).resolve().parents[2] / ".scan-local.example.txt"
    body = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert body and all(ln.startswith("#") for ln in body)
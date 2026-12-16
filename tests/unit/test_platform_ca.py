"""Unit tests for the CA_Tool (scripts/platform-ca.py).

Covers the commands, file permissions, refusals, output without secrets and the import audit.

"""

from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import os
import stat
import sys
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "platform-ca.py"
_spec = importlib.util.spec_from_file_location("platform_ca_unit", _PATH)
ca_tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ca_tool)

PASSPHRASE = "correct horse battery staple"
posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")


@pytest.fixture(autouse=True)
def _passphrase(monkeypatch):
    monkeypatch.setattr(ca_tool.getpass, "getpass", lambda prompt="": PASSPHRASE)


@pytest.fixture
def store(tmp_path):
    if ca_tool.inside_git_tree(tmp_path):
        pytest.skip("temporary directory is inside a Git tree")
    return tmp_path / "ca"


@pytest.fixture
def ready(store):
    assert ca_tool.main(["init", "--store", str(store)]) == 0
    return store


def run(*argv, runner=None):
    return ca_tool.main([str(a) for a in argv], runner=runner)


def load(path):
    return x509.load_pem_x509_certificate(Path(path).read_bytes())


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


# --- init / issue / renew / show -------------------------------------------------


def test_init_creates_encrypted_key_and_ca(store, capsys):
    assert run("init", "--store", store) == 0
    cert = load(store / "ca.crt")
    bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert bc.ca and bc.path_length == 0
    assert ca_tool.fingerprint(cert) in capsys.readouterr().out
    key_pem = (store / "ca.key").read_bytes()
    assert b"ENCRYPTED" in key_pem
    with pytest.raises(TypeError):
        serialization.load_pem_private_key(key_pem, None)
    serialization.load_pem_private_key(key_pem, PASSPHRASE.encode())


def test_init_rejects_mismatched_passphrases(store, monkeypatch, capsys):
    answers = iter(["one", "two"])
    monkeypatch.setattr(ca_tool.getpass, "getpass", lambda prompt="": next(answers))
    assert run("init", "--store", store) == 1
    assert not (store / "ca.key").exists()


def test_issue_ip_and_dns(ready, capsys):
    assert run("issue", "--store", ready, "--server", "main", "--ip", "192.0.2.5", "--dns", "ex.org") == 0
    folder = ready / "servers" / "main"
    leaf = load(folder / "server.crt")
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(i) for i in san.get_values_for_type(x509.IPAddress)] == ["192.0.2.5"]
    assert san.get_values_for_type(x509.DNSName) == ["ex.org"]
    assert (leaf.not_valid_after_utc - leaf.not_valid_before_utc).days <= 397
    ca_cert = load(ready / "ca.crt")
    ca_cert.public_key().verify(leaf.signature, leaf.tbs_certificate_bytes, ec.ECDSA(leaf.signature_hash_algorithm))
    for name in ("server.key", "trust-bundle.pem", "platform-ca.crt"):
        assert (folder / name).is_file()
    assert b"ENCRYPTED" not in (folder / "server.key").read_bytes()
    out = capsys.readouterr().out
    assert ca_tool.fingerprint(leaf) in out


def test_issue_requires_a_name_and_refuses_duplicates(ready):
    assert run("issue", "--store", ready, "--server", "s1") == 1
    assert run("issue", "--store", ready, "--server", "s1", "--dns", "a.org") == 0
    before = (ready / "servers" / "s1" / "server.key").read_bytes()
    assert run("issue", "--store", ready, "--server", "s1", "--dns", "a.org") == 1
    assert (ready / "servers" / "s1" / "server.key").read_bytes() == before


def test_issue_rejects_bad_ip(ready):
    assert run("issue", "--store", ready, "--server", "s1", "--ip", "999.1.1.1") == 1


def test_wrong_passphrase_retries_three_times_then_fails(ready, monkeypatch):
    calls = []

    def fake(prompt=""):
        calls.append(prompt)
        return "wrong"

    monkeypatch.setattr(ca_tool.getpass, "getpass", fake)
    assert run("issue", "--store", ready, "--server", "s1", "--dns", "a.org") == 1
    assert len(calls) == 3
    assert not (ready / "servers" / "s1").exists()


def test_wrong_passphrase_then_correct_succeeds(ready, monkeypatch):
    answers = iter(["bad", PASSPHRASE])
    monkeypatch.setattr(ca_tool.getpass, "getpass", lambda prompt="": next(answers))
    assert run("issue", "--store", ready, "--server", "s1", "--dns", "a.org") == 0


def test_renew_keeps_names_changes_key_and_keeps_bundle(ready, tmp_path):
    run("issue", "--store", ready, "--server", "s1", "--ip", "192.0.2.5", "--dns", "a.org")
    folder = ready / "servers" / "s1"
    old_cert, old_key = load(folder / "server.crt"), (folder / "server.key").read_bytes()
    extra = _make_root(tmp_path / "root.pem")
    assert run("trust", "add", "--store", ready, "--server", "s1", tmp_path / "root.pem") == 0
    bundle_before = (folder / "trust-bundle.pem").read_bytes()
    assert run("renew", "--store", ready, "--server", "s1") == 0
    new_cert = load(folder / "server.crt")
    assert ca_tool._sans(new_cert) == ca_tool._sans(old_cert)
    assert (folder / "server.key").read_bytes() != old_key
    assert new_cert.public_key().public_numbers() != old_cert.public_key().public_numbers()
    assert (folder / "trust-bundle.pem").read_bytes() == bundle_before
    assert extra in bundle_before


def test_renew_unknown_server_fails(ready):
    assert run("renew", "--store", ready, "--server", "nope") == 1


def test_show_lists_ca_and_servers_without_keys(ready, capsys):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    capsys.readouterr()
    assert run("show", "--store", ready) == 0
    out = capsys.readouterr().out
    assert "Platform_CA" in out and "Server s1" in out and "a.org" in out
    assert "PRIVATE KEY" not in out


def test_show_without_ca_fails(store):
    assert run("show", "--store", store) == 1


# --- permissions -----------------------------------------------------------------


@posix_only
def test_permissions_are_user_only(ready):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    assert mode(ready) == 0o700
    assert mode(ready / "servers") == 0o700
    assert mode(ready / "servers" / "s1") == 0o700
    for path in (ready / "ca.key", ready / "ca.crt", *(ready / "servers" / "s1").iterdir()):
        assert mode(path) == 0o600, path


@posix_only
def test_permissions_after_renew_and_csr(ready):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    run("renew", "--store", ready, "--server", "s1")
    run("csr", "--store", ready, "--server", "s2", "--dns", "b.org")
    for folder in (ready / "servers" / "s1", ready / "servers" / "s2"):
        assert mode(folder) == 0o700
        for path in folder.iterdir():
            assert mode(path) == 0o600, path


# --- refusals --------------------------------------------------------------------


def test_init_refuses_existing_ca_without_changes(ready, capsys):
    before = {p.name: p.read_bytes() for p in ready.iterdir()}
    assert run("init", "--store", ready) == 1
    assert {p.name: p.read_bytes() for p in ready.iterdir()} == before
    assert "already exists" in capsys.readouterr().err


def test_init_refuses_when_only_key_exists(store):
    store.mkdir()
    (store / "ca.key").write_bytes(b"x")
    assert run("init", "--store", store) == 1
    assert not (store / "ca.crt").exists()


def test_init_refuses_git_tree(tmp_path, capsys):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    target = repo / "inner" / "ca"
    assert run("init", "--store", target) == 1
    assert not target.exists()
    assert "Git" in capsys.readouterr().err


def test_init_rejects_bad_years(store):
    assert run("init", "--store", store, "--years", "0") == 1
    assert not store.exists()


@pytest.mark.parametrize("bad", ["../evil", "a/b", "a b", ".hidden", "x;y", "a\\b", "x" * 80])
def test_bad_server_names_are_refused(ready, bad):
    assert run("issue", "--store", ready, "--server", bad, "--dns", "a.org") == 1
    assert run("renew", "--store", ready, "--server", bad) == 1
    assert run("csr", "--store", ready, "--server", bad, "--dns", "a.org") == 1
    assert run("deploy", "--store", ready, "--server", bad, "--to", "u@h", runner=lambda a: 0) == 1
    assert not (ready / "servers").exists()
    assert not (ready.parent / "evil").exists()


def test_issue_without_ca_fails(store):
    assert run("issue", "--store", store, "--server", "s1", "--dns", "a.org") == 1


# --- csr / trust / install-institutional -----------------------------------------


def _make_root(path: Path) -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Inst Root")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(pem)
    path.with_suffix(".key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return pem


def _sign_csr(root_pem: Path, csr_path: Path, out: Path) -> None:
    root = x509.load_pem_x509_certificate(root_pem.read_bytes())
    root_key = serialization.load_pem_private_key(root_pem.with_suffix(".key.pem").read_bytes(), None)
    csr = x509.load_pem_x509_csr(csr_path.read_bytes())
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(csr.subject).issuer_name(root.subject).public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=300))
        .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, critical=False)
        .sign(root_key, hashes.SHA256())
    )
    out.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def test_csr_trust_and_install_institutional(ready, tmp_path, capsys):
    assert run("csr", "--store", ready, "--server", "s1", "--dns", "a.org", "--ip", "192.0.2.1") == 0
    folder = ready / "servers" / "s1"
    csr = x509.load_pem_x509_csr((folder / "server.csr").read_bytes())
    assert csr.is_signature_valid
    # Same server twice is refused without changes.
    key = (folder / "server.key").read_bytes()
    assert run("csr", "--store", ready, "--server", "s1", "--dns", "a.org") == 1
    assert (folder / "server.key").read_bytes() == key

    root_pem = tmp_path / "root.pem"
    _make_root(root_pem)
    signed = tmp_path / "signed.pem"
    _sign_csr(root_pem, folder / "server.csr", signed)
    assert run("install-institutional", "--store", ready, "--server", "s1", "--cert", signed, "--root", root_pem) == 0
    assert ca_tool.fingerprint(load(folder / "server.crt")) == ca_tool.fingerprint(load(signed))
    bundle = x509.load_pem_x509_certificates((folder / "trust-bundle.pem").read_bytes())
    assert len(bundle) == 1
    # Trust add is idempotent.
    assert run("trust", "add", "--store", ready, "--server", "s1", root_pem) == 0
    assert "already present" in capsys.readouterr().out
    assert len(x509.load_pem_x509_certificates((folder / "trust-bundle.pem").read_bytes())) == 1


def test_install_institutional_refuses_mismatched_certificate(ready, tmp_path):
    run("csr", "--store", ready, "--server", "s1", "--dns", "a.org")
    run("csr", "--store", ready, "--server", "s2", "--dns", "b.org")
    root_pem = tmp_path / "root.pem"
    _make_root(root_pem)
    signed = tmp_path / "signed.pem"
    _sign_csr(root_pem, ready / "servers" / "s2" / "server.csr", signed)
    assert run("install-institutional", "--store", ready, "--server", "s1", "--cert", signed, "--root", root_pem) == 1
    assert not (ready / "servers" / "s1" / "server.crt").exists()


def test_trust_add_rejects_non_pem(ready, tmp_path):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    junk = tmp_path / "junk.pem"
    junk.write_text("not a certificate")
    assert run("trust", "add", "--store", ready, "--server", "s1", junk) == 1
    assert run("trust", "add", "--store", ready, "--server", "s1", tmp_path / "missing.pem") == 1


# --- deploy ----------------------------------------------------------------------


class FakeRunner:
    def __init__(self, fail_on=None):
        self.calls: list[list[str]] = []
        self.fail_on = fail_on

    def __call__(self, argv):
        self.calls.append(list(argv))
        return 1 if self.fail_on and argv[0] == self.fail_on else 0


def test_deploy_sends_only_server_files(ready, capsys):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    folder = ready / "servers" / "s1"
    fake = FakeRunner()
    assert run("deploy", "--store", ready, "--server", "s1", "--to", "admin@192.0.2.9", runner=fake) == 0
    scp = next(c for c in fake.calls if c[0] == "scp")
    sent = [Path(p) for p in scp[3:-1]]
    assert sorted(p.name for p in sent) == ["platform-ca.crt", "server.crt", "server.key", "trust-bundle.pem"]
    assert all(p.parent == folder.resolve() for p in sent)
    assert not any("ca.key" in a for c in fake.calls for a in c)
    assert scp[1:3] == ["-q", "--"] and scp[-1].startswith("admin@192.0.2.9:/tmp/rocket-tls-")
    install = " ".join(next(c for c in fake.calls if "sudo install -d" in c[-1])[-1:])
    assert "-o root -g 65532 -m 0640" in install and "server.key" in install
    assert "-g 0 -m 0644" in install
    assert "/etc/rocket-platform/tls" in install
    assert fake.calls[-1][-1].startswith("rm -rf /tmp/rocket-tls-")
    assert PASSPHRASE not in capsys.readouterr().out


def test_deploy_ssh_options_end_before_host(ready):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    fake = FakeRunner()
    run("deploy", "--store", ready, "--server", "s1", "--to", "admin" "@" "host.example", runner=fake)
    for call in fake.calls:
        if call[0] == "ssh":
            assert call[call.index("--") + 1] == "admin" "@" "host.example"


def test_deploy_ipv6_target_is_bracketed_for_scp(ready):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    fake = FakeRunner()
    assert run("deploy", "--store", ready, "--server", "s1", "--to", "admin@fd00::1", runner=fake) == 0
    scp = next(c for c in fake.calls if c[0] == "scp")
    assert scp[-1].startswith("admin@[fd00::1]:")


def test_deploy_cleans_up_when_scp_fails(ready):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    fake = FakeRunner(fail_on="scp")
    assert run("deploy", "--store", ready, "--server", "s1", "--to", "admin" "@" "h.example", runner=fake) == 1
    assert fake.calls[-1][-1].startswith("rm -rf /tmp/rocket-tls-")
    assert not any("sudo install" in c[-1] for c in fake.calls)


@pytest.mark.parametrize(
    "target",
    [
        "-oProxyCommand=touch /tmp/x@host",
        "-oProxyCommand=x@host",
        "user@-oProxyCommand=x",
        "user@-host",
        "user;rm -rf /@host",
        "user@host;reboot",
        "user@host$(id)",
        "user@host`id`",
        "user@host && id",
        "user@host\nid",
        "us er@host",
        "user@@host",
        "a@b@c",
        "user@",
        "@host",
        "host",
        "",
        "user@ho st",
        "user@host|id",
    ],
)
def test_deploy_refuses_bad_targets(ready, target):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    fake = FakeRunner()
    assert run("deploy", "--store", ready, "--server", "s1", f"--to={target}", runner=fake) == 1
    assert fake.calls == []


@pytest.mark.parametrize("target", ["root@192.0.2.1", "deploy_user" "@" "srv-1.example.org", "a@localhost", "u@fd00::1"])
def test_parse_target_accepts_valid(target):
    user, host = ca_tool.parse_target(target)
    assert f"{user}@{host}" == target


@pytest.mark.skipif(os.name == "nt", reason="symlinks need privileges on Windows")
def test_deploy_refuses_symlinked_file(ready, tmp_path):
    run("issue", "--store", ready, "--server", "s1", "--dns", "a.org")
    folder = ready / "servers" / "s1"
    (folder / "server.key").unlink()
    (folder / "server.key").symlink_to(ready / "ca.key")
    fake = FakeRunner()
    assert run("deploy", "--store", ready, "--server", "s1", "--to", "u" "@" "h.example", runner=fake) == 1
    assert fake.calls == []


def test_deploy_file_list_never_includes_ca_key():
    assert all(name not in ("ca.key", "ca.crt") for name, _ in ca_tool.DEPLOY_FILES)


# --- output without secrets ------------------------------------------------------


def test_no_command_prints_secrets(store, tmp_path, capsys):
    root_pem = tmp_path / "root.pem"
    _make_root(root_pem)
    steps = [
        ("init", "--store", store),
        ("issue", "--store", store, "--server", "s1", "--dns", "a.org"),
        ("renew", "--store", store, "--server", "s1"),
        ("csr", "--store", store, "--server", "s2", "--dns", "b.org"),
        ("trust", "add", "--store", store, "--server", "s1", root_pem),
        ("show", "--store", store),
        ("init", "--store", store),
        ("issue", "--store", store, "--server", "../x", "--dns", "a.org"),
    ]
    for step in steps:
        run(*step)
    run("deploy", "--store", store, "--server", "s1", "--to", "u" "@" "h.example", runner=FakeRunner())
    captured = capsys.readouterr()
    text = captured.out + captured.err
    ca_key_pem = (store / "ca.key").read_bytes().decode()
    body = [l for l in ca_key_pem.splitlines() if not l.startswith("-----")]
    assert PASSPHRASE not in text
    assert "PRIVATE KEY" not in text
    assert all(line not in text for line in body)
    srv_body = (store / "servers" / "s1" / "server.key").read_text().splitlines()[1]
    assert srv_body not in text


# --- import audit ----------------------------------------------------------------


def test_imports_only_stdlib_and_cryptography():
    tree = ast.parse(_PATH.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            roots.add((node.module or "").split(".")[0])
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") in ("__import__", "import_module"):
            pytest.fail("dynamic import")
    allowed = set(sys.stdlib_module_names) | {"cryptography", "__future__"}
    assert roots <= allowed, roots - allowed
    assert "cryptography" in roots

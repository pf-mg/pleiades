"""Static checks of the worker installers (the scripts are exercised for real by hand).

"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

INSTALL = Path(__file__).resolve().parents[2] / "worker" / "install"
PS1 = INSTALL / "pleiades-worker-start.ps1"
SH = INSTALL / "install.sh"


def _powershell() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def test_scripts_are_ascii_and_the_shell_script_uses_lf():
    for path in (PS1, SH):
        path.read_bytes().decode("ascii")
    assert b"\r\n" not in SH.read_bytes()


@pytest.mark.skipif(_powershell() is None, reason="PowerShell not available")
def test_powershell_script_parses_and_has_a_single_mode():
    script = (
        f"$e=$null; [void][Management.Automation.Language.Parser]::ParseFile('{PS1}',[ref]$null,[ref]$e);"
        "if ($e) { $e | % Message; exit 1 };"
        # Read the parameter sets from the syntax tree: Get-Command returns none for an external
        # script under Windows PowerShell 5.1, which made this test depend on which shell was found.
        f"$ast=[Management.Automation.Language.Parser]::ParseFile('{PS1}',[ref]$null,[ref]$null);"
        "'params=' + @($ast.ParamBlock.Parameters).Count;"
        "$ast.ParamBlock.Parameters.Attributes.NamedArguments | ? ArgumentName -eq 'ParameterSetName' | % { 'set=' + $_.Argument.Value };"
        "if ($ast.ParamBlock.Attributes.NamedArguments | ? ArgumentName -eq 'DefaultParameterSetName') { 'set=default' }"
    )
    result = subprocess.run([_powershell(), "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.split()
    assert any(line.startswith("params=") and int(line.split("=")[1]) > 0 for line in lines), result.stdout
    # No named parameter set: every parameter belongs to the single default set.
    assert not [line for line in lines if line.startswith("set=")], result.stdout


def test_powershell_gateway_mode_contract():
    text = PS1.read_text()
    gateway = text
    assert '$TaskName = "pleiades-worker"' in text
    assert "pleiades-worker.exe" in gateway
    assert "$env:COMPUTERNAME" in text  # default worker name: the machine name
    assert "cli.commands" in gateway and "cli.headless" not in gateway
    # Only its own process is stopped, so a running worker of another installation is untouched.
    assert "$_.Path -eq $exe" in gateway
    # The registration code travels by environment, never by command line.
    assert "PLEIADES_REGISTRATION_CODE" in gateway and '"--code"' not in gateway
    assert "AtStartup" in gateway and "AtLogOn" in gateway
    # No inbound port in the gateway mode.
    assert "NetFirewallRule" not in gateway.replace("#", "")


def test_powershell_has_no_previous_worker_mode():
    text = PS1.read_text()
    for removed in ("-Legacy", "cli.headless", "PLEIADES_LOCAL_API_PORT", "-AdvertiseAddress", "-ServerUrl"):
        assert removed not in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_install_sh_syntax():
    result = subprocess.run(["bash", "-n"], input=SH.read_bytes(), capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck not available")
def test_install_sh_shellcheck():
    result = subprocess.run(["shellcheck", str(SH)], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout


def test_install_sh_contract():
    text = SH.read_text()
    assert 'SERVICE="pleiades-worker"' in text
    assert "useradd --system" in text and "/usr/sbin/nologin" in text
    assert "NoNewPrivileges=true" in text and "ProtectSystem=strict" in text
    # The bundle brings its own interpreter and dependencies: nothing is resolved on the machine.
    assert "pip install" not in text and "uv " not in text.replace("--uninstall", "")
    assert "sha256sum" in text and "worker-bundles/manifest.json" in text and "-m cli" in text
    assert "auto|ollama|vllm" in text
    # Idempotent: registers only when there is no token, and the unit is replaced atomically.
    assert "worker.token" in text and 'mv "${UNIT}.new" "$UNIT"' in text
    # The registration code goes by environment, never by command line.
    assert "PLEIADES_REGISTRATION_CODE" in text and "--code" in text.split("while [", 1)[1].split("done", 1)[0]
    assert 'register --code' not in text
    # The service listens on no port.
    assert "ListenStream" not in text


def test_install_sh_platform_certificate_contract():
    text = SH.read_text()
    assert "--pinnedpubkey" in text and "platform-ca.crt" in text and "trust-bundle.pem" in text
    # The fingerprint is checked before anything is installed, and both values are shown on mismatch.
    assert text.index("prepare_platform_trust\n") < text.index("useradd --system")
    assert "expected:" in text and "received:" in text
    # System store: Debian-like and RHEL-like, through sudo when not root, only after asking.
    assert "update-ca-certificates" in text and "update-ca-trust" in text and "sudo" in text
    assert "/dev/tty" in text and "--no-system-trust" in text
    assert '${STATE_DIR}/trust-bundle.pem' in text

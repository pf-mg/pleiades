"""Static checks of the worker installers (the scripts are exercised for real by hand).

Validates: Requirements 9.4, 9.7, 9.8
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
def test_powershell_script_parses_and_has_both_parameter_sets():
    script = (
        f"$e=$null; [void][Management.Automation.Language.Parser]::ParseFile('{PS1}',[ref]$null,[ref]$e);"
        "if ($e) { $e | % Message; exit 1 };"
        f"(Get-Command '{PS1}').ParameterSets | % Name"
    )
    result = subprocess.run([_powershell(), "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    assert set(result.stdout.split()) == {"Gateway", "Legacy"}


def test_powershell_gateway_mode_contract():
    text = PS1.read_text()
    gateway = text.split("# ---- Gateway worker", 1)[1]
    assert 'DefaultParameterSetName = "Gateway"' in text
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


def test_powershell_keeps_the_legacy_mode():
    text = PS1.read_text()
    legacy = text.split('if ($PSCmdlet.ParameterSetName -eq "Legacy") {', 1)[1].split("# ---- Gateway worker", 1)[0]
    assert "cli.headless" in legacy
    assert "PLEIADES_LOCAL_API_PORT" in legacy
    assert '$taskName = "pleiades-worker"' in legacy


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
    assert "uv pip install" in text and "pip install" not in text.replace("uv pip install", "")
    assert "auto|ollama|vllm" in text
    # Idempotent: registers only when there is no token, and the unit is replaced atomically.
    assert "worker.token" in text and 'mv "${UNIT}.new" "$UNIT"' in text
    # The registration code goes by environment, never by command line.
    assert "PLEIADES_REGISTRATION_CODE" in text and "--code" in text.split("while [", 1)[1].split("done", 1)[0]
    assert 'register --code' not in text
    # The service listens on no port.
    assert "ListenStream" not in text

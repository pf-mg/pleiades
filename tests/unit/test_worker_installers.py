"""Static checks of the worker installers (the scripts are exercised for real by hand).

"""
from __future__ import annotations

import shutil
import subprocess
import sys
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


@pytest.mark.skipif(shutil.which("bash") is None or sys.platform == "win32", reason="bash not available")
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


# --- Ollama distribution: the installers never reach Ollama's own download site ---

PS1_INSTALLER = INSTALL / "templates" / "install.ps1"


def test_install_sh_has_no_ollama_download_address():
    assert "ollama.com" not in SH.read_text().lower()


def test_install_ps1_downloads_only_from_the_injected_server_url():
    import re

    text = PS1_INSTALLER.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))

    # ollama.com appears only inside the manual-install hint messages, never in a download call.
    for line in code.splitlines():
        if "ollama.com" in line.lower():
            assert "$manual =" in line or line.lstrip().startswith("Write-Host"), line
            assert not re.search(r"Invoke-(WebRequest|RestMethod)|GetAsync|DownloadFile|Start-BitsTransfer", line), line

    # Every download call takes its address from the injected server URL (directly or through a base built from it).
    assert "$base = $Url.TrimEnd('/') + '/runtime-installers/ollama/'" in code
    assert "$fileUrl = $base + $file" in code
    assert "Save-OllamaInstaller -Url $Server" in code
    assert "$manifestUrl = $Server.TrimEnd('/') + '/worker-bundles/manifest.json'" in code
    assert "$Url.TrimEnd('/') + '/trust-bundle.pem'" in code

    # No literal http(s) address other than ollama.com hints and the loopback probes of the local runtimes.
    literals = re.findall(r"https?://[^\s'\"`)]+", code)
    allowed = ("https://ollama.com/download", "http://127.0.0.1:")
    unexpected = [u for u in literals if not u.startswith(allowed) and "<host>" not in u]
    assert unexpected == [], unexpected


def test_install_ps1_never_writes_ollama_settings():
    import re

    code = PS1_INSTALLER.read_text()
    # No Tuning_Variable is named in a write: the names come only from the Variable_Plan of the worker CLI, and the
    # old unconditional write before the Ollama setup and the unconditional removal are gone (spec 6.1).
    writes = re.findall(r"SetEnvironmentVariable\(\s*'([^']+)'", code)
    assert writes == []
    assert "SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS'" not in code
    install_body = code[code.index("function Install-Ollama {"):code.index("function Remove-Ollama {")]
    assert "OLLAMA_MAX_LOADED_MODELS" not in install_body
    assert "OLLAMA_MAX_LOADED_MODELS" not in code[code.index("function Remove-Ollama {"):code.index("if ($Uninstall -or $Unregister) {")]
    # The tuning step asks the CLI for the plan and runs once, after the part that installs or starts Ollama.
    assert "'tuning-plan'" in code and "function Set-TuningVariables" in code
    main = code[code.index("$ollamaFresh = $false"):]
    assert main.index("[void] (Install-Ollama)") < main.index("Invoke-TuningStep", main.index("$plan -ne 'start'"))
    assert not re.search(r"\bsetx\b", code, re.IGNORECASE)
    # No Ollama config or database file, and no auto-update switch.
    for forbidden in ("config.json", "db.sqlite", "OLLAMA_AUTO_UPDATE", "auto_update", "autoUpdate", "OLLAMA_HOST ="):
        assert forbidden not in code, forbidden
    # The only file created under %LOCALAPPDATA%\Ollama is the empty 'upgraded' marker.
    assert code.count("'Ollama\\upgraded'") >= 1


def test_install_ps1_remove_ollama_is_scoped_and_keeps_user_data():
    import re

    text = PS1_INSTALLER.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))

    # The switch exists, is rejected without -Uninstall/-Unregister, and runs only from the uninstall branch.
    assert "[switch] $RemoveOllama" in code
    assert "if ($RemoveOllama -and -not ($Uninstall -or $Unregister))" in code
    branch = code[code.index("if ($Uninstall -or $Unregister) {"):code.index("Save-TrustBundle -Url $Server")]
    assert "if ($RemoveOllama) { Remove-Ollama }" in branch
    assert branch.index("Remove-Worker") < branch.index("Remove-Ollama")

    # Ollama's own uninstaller, silent, with a timeout; processes are stopped by image path first.
    body = code[code.index("function Remove-Ollama {"):code.index("if ($Uninstall -or $Unregister) {")]
    assert "unins000.exe" in body and "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" in body
    assert "WaitForExit(5 * 60 * 1000)" in body
    assert "'ollama app', 'ollama'" in body
    assert body.index("Stop-Process") < body.index("[System.Diagnostics.Process]::Start")

    # Models and user data are never deleted.
    assert not re.search(r"Remove-Item[^\n]*\.ollama|\.ollama[^\n]*Remove-Item|Remove-Item[^\n]*USERPROFILE", code)
    assert "USERPROFILE" not in body.replace("%USERPROFILE%", "")

    # Without the switch the script never mentions Ollama's uninstaller outside Remove-Ollama.
    assert text.split("#>", 1)[1].count("unins000.exe") == body.count("unins000.exe")


def test_install_ps1_defender_exclusion_is_opt_in_and_needs_elevation():
    text = PS1_INSTALLER.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "[switch] $DefenderExclusion" in code
    # The only call that adds an exclusion sits behind the switch, and the function checks elevation before Add-MpPreference.
    assert code.count("Add-DefenderExclusion") == 2  # the call and the definition
    assert "if ($DefenderExclusion) { Add-DefenderExclusion }" in code
    body = code[code.index("function Add-DefenderExclusion {"):code.index("function Remove-DefenderExclusion {")]
    assert body.index("Test-Elevated") < body.index("Add-MpPreference -ExclusionPath")
    # Only the exclusion that the record holds is removed, and only the folder of Ollama is ever added.
    removal = code[code.index("function Remove-DefenderExclusion {"):code.index("function Remove-TuningRecord {")]
    assert "defender_exclusion" in removal and "Remove-MpPreference -ExclusionPath $path" in removal
    assert code.count("Add-MpPreference") == 1


# --- Windowless worker: the scheduled task runs pleiades-workerw.exe and the agent logs to a file ---


def test_install_ps1_task_runs_the_windowless_exe_and_stop_worker_finds_it():
    text = PS1_INSTALLER.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))

    assert "$WorkerExeW = Join-Path $AppDir 'python\\pleiades-workerw.exe'" in code
    task = code[code.index("function Register-WorkerTask {"):code.index("function Test-Runtime {")]
    assert "New-ScheduledTaskAction -Execute $WorkerExeW -Argument '-m cli run'" in task
    assert "$WorkerExe " not in task and "$WorkerExe)" not in task
    # Hand-run commands (register, allocation, status) keep the console exe.
    assert "& $WorkerExe -m cli @Arguments" in code
    # Stop-Worker matches both process names, by path under the app folder.
    stop = code[code.index("function Stop-Worker {"):code.index("function Remove-Worker {")]
    assert "'pleiades-worker', 'pleiades-workerw'" in stop and "StartsWith($AppDir" in stop
    # The bundle must contain it, and the log location is shown.
    assert "The bundle does not contain $WorkerExeW" in code
    assert "logs\\worker.log" in code


def test_install_ps1_ollama_success_message_and_path_refresh():
    text = PS1_INSTALLER.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "Open a new terminal to use the ollama command (for example: ollama list)." in code
    body = code[code.index("function Install-Ollama {"):code.index("function Remove-Ollama {")]
    assert body.index("Update-SessionPath") < body.index("Open a new terminal")
    refresh = code[code.index("function Update-SessionPath {"):code.index("function Install-Ollama {")]
    assert "'Machine'" in refresh and "'User'" in refresh and "catch { }" in refresh


def test_bundle_script_documents_the_windowless_exe():
    text = (INSTALL.parents[1] / "scripts" / "build-worker-bundle.py").read_text()
    assert "python/pleiades-workerw.exe" in text


def test_install_ps1_probes_only_ollama_and_defaults_the_runtime_to_auto():
    text = PS1_INSTALLER.read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    probe = code[code.index("function Test-Runtime {"):code.index("function Get-OllamaPlan {")]
    assert "api/version" in probe and "8001" not in probe and "vllm" not in probe.lower() and "/v1/models" not in probe
    # The saved setting is written after registration and before the task starts, and never overrides a choice.
    assert "@('default-runtime', 'auto')" in code
    assert code.index("Register-Worker }") < code.index("@('default-runtime', 'auto')") < code.index("\nRegister-WorkerTask\n")


def test_default_runtime_command_keeps_an_existing_choice(tmp_path, monkeypatch):
    from cli import commands, state

    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path))
    monkeypatch.setattr(state, "_restrict", lambda path: None)
    assert commands.main(["default-runtime", "ollama"]) == 0
    assert state.load_config()["runtime"] == "ollama"
    state.update_config(runtime="vllm", name="box")
    assert commands.main(["default-runtime", "ollama"]) == 0
    assert state.load_config() == {"runtime": "vllm", "name": "box"}
    state.save_config({"name": "box"})  # an older install: no runtime saved
    assert commands.main(["default-runtime", "ollama"]) == 0
    assert state.load_config() == {"name": "box", "runtime": "ollama"}
    # The environment variable still wins over the saved value.
    from cli.agent import RuntimeSettings

    monkeypatch.setenv("PLEIADES_WORKER_RUNTIME", "vllm")
    assert RuntimeSettings.from_env(state.load_config()).runtime == "vllm"

# --- Install modes (user, system), tuning off by default, environment-only code ---


def _ps1_code() -> str:
    text = PS1_INSTALLER.read_text()
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


@pytest.mark.skipif(_powershell() is None, reason="PowerShell not available")
def test_install_ps1_parses_and_declares_mode_and_tuning_parameters():
    script = (
        f"$e=$null; $ast=[Management.Automation.Language.Parser]::ParseFile('{PS1_INSTALLER}',[ref]$null,[ref]$e);"
        "if ($e) { $e | % Message; exit 1 };"
        "$ast.ParamBlock.Parameters | % { $_.Name.VariablePath.UserPath + ':' + $_.StaticType.Name };"
        "$ast.ParamBlock.Parameters | ? { $_.Name.VariablePath.UserPath -eq 'Mode' } | % { $_.Attributes } | "
        "? { $_.TypeName.Name -eq 'ValidateSet' } | % { $_.PositionalArguments | % { 'set=' + $_.Value } }"
    )
    result = subprocess.run([_powershell(), "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.split()
    assert "Mode:String" in lines and "OllamaTuning:SwitchParameter" in lines
    assert "set=user" in lines and "set=system" in lines


def test_install_ps1_modes_pick_the_task_trigger_principal_and_folder():
    code = _ps1_code()
    assert "[ValidateSet('user', 'system')] [string] $Mode = 'user'" in code
    assert "Join-Path $env:ProgramData 'Pleiades\\worker'" in code and "Join-Path $env:LOCALAPPDATA 'Pleiades\\worker'" in code
    task = code[code.index("function Register-WorkerTask {"):code.index("function Test-Runtime {")]
    system, user = task.split("} else {", 1)
    assert "New-ScheduledTaskTrigger -AtStartup" in system
    assert "-UserId 'SYSTEM' -LogonType ServiceAccount" in system
    assert "New-ScheduledTaskTrigger -AtLogOn" in user and "-RunLevel Limited" in user and "AtStartup" not in user
    # System mode is refused without elevation, before anything is changed.
    assert "if ($Mode -eq 'system' -and -not (Test-Elevated))" in code
    assert code.index("-not (Test-Elevated))") < code.index("Save-TrustBundle -Url $Server -Directory")


def test_install_ps1_ollama_tuning_is_off_unless_requested():
    code = _ps1_code()
    assert "[switch] $OllamaTuning" in code
    body = code[code.index("function Invoke-TuningStep {"):]
    assert body.index("if (-not $OllamaTuning)") < body.index("Get-NvidiaInfo")
    # The only caller of the plan and the write functions is the tuning step behind that gate.
    assert code.count("Invoke-TuningPlan -Nvidia") == 1 and code.count("Set-TuningVariables -Plan") == 1


def test_install_ps1_registration_code_travels_only_in_the_environment():
    import re

    code = _ps1_code()
    assert "$env:PLEIADES_CODE = $plain" in code
    assert not re.search(r"--code|-Code\b|\$Code\b", code)
    register = code[code.index("function Register-Worker {"):code.index("function Register-WorkerTask {")]
    assert "'register', '--server'" in register and "$plain" not in register.split("Invoke-WorkerCli", 1)[1].split("\n", 1)[0]
    assert not re.search(r"Write-Host[^\n]*\$(plain|env:PLEIADES_CODE)", register)


def test_install_sh_modes_and_user_unit_contract():
    text = SH.read_text()
    assert "--mode) MODE=" in text and "--mode must be user or system" in text
    # User mode: no root, a "systemd --user" unit, the lingering report with the command to enable it.
    assert "systemctl --user" in text and "WantedBy=default.target" in text
    assert "--mode user must run as the account" in text
    assert "loginctl show-user" in text and "enable-linger" in text and "report_linger" in text
    assert "PLEIADES_WORKER_INSTALL_MODE=user" in text  # lets the agent know it may update itself
    # The system unit keeps its dedicated user and hardening; sudo is only for the system mode.
    assert "User=${SVC_USER}" in text and "ProtectSystem=strict" in text
    assert '[ "$MODE" = "user" ] || [ "$(id -u)" -eq 0 ] || reexec_with_sudo' in text
    # The user unit holds no secret on the command line and listens on no port.
    assert "ListenStream" not in text


def test_install_ps1_uninstall_options_keep_or_remove_the_registration():
    code = _ps1_code()
    branch = code[code.index("if ($Uninstall -or $Unregister) {"):code.index("Save-TrustBundle -Url $Server")]
    # -Unregister revokes first; plain -Uninstall keeps the state folder.
    assert "if ($Unregister -and (Test-Registered))" in branch and "@('unregister')" in branch
    assert "$cliArguments = @('uninstall')" in branch
    assert "if (-not $Unregister) { $cliArguments += '--keep-state' }" in branch
    assert "-Unregister to remove it as well" in branch


def test_install_sh_uninstall_options_keep_or_remove_the_registration():
    text = SH.read_text()
    start = text.index('if [ "$UNINSTALL" -eq 1 ]; then')
    block = text[start:text.index('[ -n "$SERVER" ] || die', start)]
    assert "--uninstall) UNINSTALL=1" in text and "--unregister) UNREGISTER=1" in text
    assert '[ "$UNREGISTER" -eq 0 ] || keep=()' in block and "keep=(--keep-state)" in block
    assert 'rm -rf "$STATE_DIR"' in block and 'if [ "$UNREGISTER" -eq 1 ]; then' in block
    assert "add --unregister to remove it" in block


# --- llama.cpp is the default runtime: installed by both installers, opt out, never fails the install ---


def test_install_ps1_installs_llamacpp_by_default_after_the_task_and_never_fails_the_install():
    code = _ps1_code()
    assert "[switch] $NoLlamaCpp" in code
    assert "@('runtime', 'install', 'llamacpp')" in code
    body = code[code.index("function Install-LlamaCpp {"):code.index("function Test-Runtime {")]
    assert "try {" in body and "catch {" in body and "return $false" in body and "throw" not in body
    assert "PLEIADES_WORKER_HOME" in body  # the retry command names the state folder of the mode
    # After the worker files and the task are in place, before the Ollama step; -NoLlamaCpp skips it.
    assert code.index("\nRegister-WorkerTask\n") < code.index("Install-LlamaCpp }") < code.index("Get-OllamaPlan -Answering")
    assert "if ($NoLlamaCpp)" in code
    # Ollama is not downloaded for a worker that has llama.cpp.
    assert "if ($llamaReady -and $plan -eq 'install') { $plan = 'llamacpp' }" in code


def test_install_sh_installs_llamacpp_by_default_with_an_opt_out_and_never_fails_the_install():
    text = SH.read_text()
    assert "--no-llamacpp) NO_LLAMACPP=1" in text and "[--no-llamacpp]" in text
    # The command sits in an if/elif condition, so a failure cannot stop the script under set -e.
    assert "elif run_cli runtime install llamacpp; then" in text
    assert text.index('"${SCTL[@]}" restart') < text.index("run_cli runtime install llamacpp")
    assert text.index("run_cli runtime install llamacpp") < text.index("Worker '${WORKER_NAME}' is installed")
    assert "cli runtime install llamacpp" in text.split("elif run_cli runtime install llamacpp; then", 1)[1].split("fi", 1)[0]

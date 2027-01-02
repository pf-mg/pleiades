"""Command line of the worker: ``register``, ``run``, ``pause``, ``resume``, ``status``, ``unregister``, ``uninstall``."""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import logging
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx

from . import doctor, local_api, ollama_tuning, state
from .pause import (
    DURATION_TOKENS,
    format_remaining,
    local_end_time,
    parse_duration_token,
    pause_active,
    record_from_gateway,
    remaining_seconds,
)
from .agent import Agent, FatalError, RuntimeSettings, build_registry, security_reports
from .benchmark import BenchmarkError, BenchmarkReport, run_benchmark
from .benchmark_llama import llamacpp_target, run_llamacpp_benchmark
from .logsetup import configure_logging
from .procflags import NO_WINDOW
from .proxy import force_loopback_no_proxy, server_proxy_url
from .tls import InsecureServerUrlError, check_server_url, context_for

REGISTER_PATH = "/pleiades/worker/register"
UNREGISTER_PATH = "/pleiades/worker/unregister"
USE_SCOPE_PATH = "/pleiades/worker/sharing"  # internal Gateway route of the use scope
PAUSE_PATH = "/pleiades/worker/pause"
RESUME_PATH = "/pleiades/worker/resume"
ALLOCATION_PATH = "/pleiades/worker/allocation"
PERSONAL_CODE_PATH = "/v1/pleiades/workers/registration-code"
USE_SCOPES = ("owner", "cluster")
# Internal Gateway values behind the two use scopes. This table is the only place that maps one to the other.
_USE_SCOPE_BODY = {"owner": "private", "cluster": "shared"}
_USE_SCOPE_TEXT = {
    "private": "owner only (only you are served)",
    "shared": "whole cluster (the cluster is served too, you first)",
}


def use_scope_body(scope: str) -> dict[str, str]:
    """Request body field of the Gateway for a use scope (``owner`` or ``cluster``)."""
    return {"sharing": _USE_SCOPE_BODY[scope]}


def use_scope_text(stored: "str | None") -> str:
    """User-facing words for the value that the Gateway stores (``private`` or ``shared``)."""
    return _USE_SCOPE_TEXT.get(stored or "private", _USE_SCOPE_TEXT["private"])


def _http(server_url: str, timeout: float = 20) -> httpx.Client:
    # Only the server is contacted here, through the corporate proxy when the environment names one.
    # The URL is checked first, so no token or code travels in clear text; https is verified with the Trust_Bundle.
    check_server_url(server_url)
    return httpx.Client(
        timeout=timeout, trust_env=False, proxy=server_proxy_url(server_url), verify=context_for(server_url) or True
    )


def _fail(message: str, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def _server_error(res: httpx.Response) -> str:
    try:
        detail = res.json().get("detail")
        if isinstance(detail, dict) and detail.get("message"):
            return f"{res.status_code}: {detail['message']}"
    except (ValueError, AttributeError):
        pass
    return f"HTTP {res.status_code}"


def cmd_register(args: argparse.Namespace) -> int:
    if state.load_token():
        return _fail("this machine is already registered. Run 'unregister' first.")
    code = args.code or os.environ.get("PLEIADES_CODE", "") or os.environ.get("PLEIADES_REGISTRATION_CODE", "")
    server = (args.server or os.environ.get("PLEIADES_SERVER_URL", "")).rstrip("/")
    if args.personal and not code:
        # The GPU of the person who runs this command: the code comes from the client port, with the personal key.
        issued = _personal_code(args)
        if isinstance(issued, int):
            return issued
        code = issued
    if not code or not server:
        return _fail("--server and --code are required (or PLEIADES_SERVER_URL and PLEIADES_CODE).")
    name = args.name or socket.gethostname()
    payload = {"code": code, "name": name, "os": platform.system()}
    if args.use_scope:
        payload.update(use_scope_body(args.use_scope))
    try:
        with _http(server) as client:
            res = client.post(server + REGISTER_PATH, json=payload)
    except httpx.HTTPError as exc:
        return _fail(f"could not reach the server ({type(exc).__name__}).")
    if res.status_code != 201:
        return _fail(f"registration refused ({_server_error(res)}).")
    data = res.json()
    state.save_token(data["token"])
    config = {"server_url": server, "worker_id": data["worker_id"], "name": data["name"]}
    if data.get("owner_email"):
        config["owner_email"] = data["owner_email"]
        config["sharing"] = data.get("sharing")
    state.save_config(config)
    print(f"Registered as '{data['name']}' ({data['worker_id']}). The token is stored in {state.state_dir() / state.TOKEN_FILE}.")
    if data.get("owner_email"):
        print(f"Personal worker of {data['owner_email']}, use scope: {use_scope_text(data.get('sharing'))}.")
    elif args.use_scope == "owner":
        print("This code is not personal, so the worker serves the whole cluster.")
    return 0


def _personal_code(args: argparse.Namespace) -> "str | int":
    """Ask the client port for a personal registration code. The key comes from the environment, never from an argument."""
    client_url = (args.client_url or os.environ.get("PLEIADES_CLIENT_URL", "")).rstrip("/")
    key = os.environ.get("PLEIADES_API_KEY", "")
    if not client_url or not key:
        return _fail("--personal needs --client-url (or PLEIADES_CLIENT_URL) and your key in PLEIADES_API_KEY.")
    try:
        with _http(client_url) as client:
            res = client.post(client_url + PERSONAL_CODE_PATH, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        return _fail(f"could not reach the server ({type(exc).__name__}).")
    if res.status_code != 201:
        return _fail(f"the personal code was refused ({_server_error_flat(res)}).")
    return str(res.json()["code"])


def _server_error_flat(res: httpx.Response) -> str:
    """Error text of the flat format of the client port (``{"error": code, "message": text}``)."""
    try:
        body = res.json()
        if isinstance(body, dict) and body.get("message"):
            return f"{res.status_code}: {body['message']}"
    except ValueError:
        pass
    return f"HTTP {res.status_code}"


def _authorized(method: str, path: str, **kwargs: object) -> "httpx.Response | int":
    token, config = state.load_token(), state.load_config()
    if not token or not config.get("server_url"):
        return _fail("this machine is not registered.")
    try:
        with _http(config["server_url"]) as client:
            return client.request(method, config["server_url"] + path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    except httpx.HTTPError as exc:
        return _fail(f"could not reach the server ({type(exc).__name__}).")


def cmd_use_scope(args: argparse.Namespace) -> int:
    body = use_scope_body(args.scope)
    res = _authorized("POST", USE_SCOPE_PATH, json=body)
    if isinstance(res, int):
        return res
    if res.status_code != 200:
        return _fail(f"the server refused ({_server_error(res)}).")
    state.update_config(**body)
    print(f"Use scope: {use_scope_text(body['sharing'])}.")
    return 0


def _refusal_lines(res: httpx.Response) -> list[str]:
    """Per-model reasons of a refused allocation (409), when the server gave them."""
    try:
        detail = res.json().get("detail")
    except (ValueError, AttributeError):
        return []
    if not isinstance(detail, dict):
        return []
    lines = [
        f"  {r.get('model')}: {r.get('reason') or r.get('code')}"
        for r in detail.get("refusals") or []
        if isinstance(r, dict)
    ]
    if detail.get("reason") == "allocation_refused":
        if detail.get("required_gb") is not None and detail.get("available_gb") is not None:
            lines.append(f"  {detail['required_gb']:g} GB required, {detail['available_gb']:g} GB available")
        lines += [f"  {m}: no VRAM figure" for m in detail.get("unknown_models") or []]
    return lines


def _fit_line(item: dict) -> str:
    def gb(value: object) -> str:
        return f"{value:g} GB" if isinstance(value, (int, float)) else "?"

    residency = item.get("residency")
    parts = [
        f"{item.get('model')}: {item.get('status')}",
        f"required {gb(item.get('required_gb'))}",
        f"usable {gb(item.get('usable_gb'))}",
    ]
    if isinstance(residency, (int, float)):
        parts.append(f"residency {residency * 100:.0f}%")
    if item.get("reason"):
        parts.append(str(item["reason"]))
    return "  " + ", ".join(parts)


def _cmd_allocation_set(args: argparse.Namespace) -> int:
    models = sorted({m.strip() for m in args.models.split(",") if m.strip()})
    if not models:
        return _fail("give at least one model, separated by commas.")
    res = _authorized("PUT", ALLOCATION_PATH, json={"models": models})
    if isinstance(res, int):
        return res
    if res.status_code != 200:
        print(f"error: the server refused ({_server_error(res)}).", file=sys.stderr)
        for line in _refusal_lines(res):
            print(line, file=sys.stderr)
        return 1
    body = res.json()
    print("Allocation set: " + ", ".join(f"{a['model']} ({a['state']})" for a in body.get("allocations") or []))
    requests = body.get("model_requests") or []
    if requests:
        print("Waiting for an administrator: " + ", ".join(str(r) for r in requests))
    return 0


def cmd_allocation(args: argparse.Namespace) -> int:
    if args.action == "set":
        if not args.models:
            return _fail("'allocation set' needs the models, e.g. 'allocation set llama3,qwen2'.")
        return _cmd_allocation_set(args)
    if args.action == "accept":
        res = _authorized("POST", ALLOCATION_PATH + "/accept")
    else:
        res = _authorized("GET", ALLOCATION_PATH)
    if isinstance(res, int):
        return res
    if res.status_code != 200:
        return _fail(f"the server refused ({_server_error(res)}).")
    body = res.json()
    if args.action == "accept":
        accepted = body.get("accepted") or []
        print("Accepted: " + ", ".join(accepted) if accepted else "Nothing is waiting for you.")
        return 0
    print("Active:  " + (", ".join(body.get("active") or []) or "none"))
    waiting = body.get("pending") or []
    print("Waiting: " + (", ".join(f"{p['model']} (asked by {p['requested_by']})" for p in waiting) or "none"))
    if waiting:
        print("Run 'allocation accept' to serve them.")
    fit = body.get("fit") or []
    print("Fit:" + ("" if fit else " none"))
    for item in fit:
        print(_fit_line(item))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    # Without a console (pleiades-workerw.exe) the log goes to <state dir>/logs/worker.log; see logsetup.
    configure_logging()
    token, config = state.load_token(), state.load_config()
    if not token or not config.get("server_url"):
        return _fail("this machine is not registered. Run 'register' first.")
    settings = RuntimeSettings.from_env(config)
    try:
        agent = Agent(config["server_url"], token, config.get("name") or socket.gethostname(), settings, config.get("worker_id"))
    except FatalError as exc:
        return _fail(str(exc))

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, agent.stop.set)
            except (NotImplementedError, RuntimeError):  # Windows event loops have no signal handlers
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(agent.stop.set))
        await agent.run()

    try:
        asyncio.run(main())
    except FatalError as exc:
        return _fail(str(exc))
    except KeyboardInterrupt:
        pass
    return 0


def _local_now() -> datetime:
    return datetime.now(timezone.utc)


def _flat_error(res: httpx.Response) -> tuple[str, dict]:
    """``(code, details)`` of the flat error body of the worker port, or ``("", {})`` for anything else."""
    try:
        body = res.json()
    except ValueError:
        return "", {}
    if not isinstance(body, dict):
        return "", {}
    details = body.get("details")
    return str(body.get("error") or ""), details if isinstance(details, dict) else {}


def cmd_pause(args: argparse.Namespace) -> int:
    seconds = parse_duration_token(args.duration)
    if seconds is None:
        print("error: 'pause' needs --for with one of: " + ", ".join(DURATION_TOKENS) + ".", file=sys.stderr)
        return 2
    res = _authorized("POST", PAUSE_PATH, json={"duration_seconds": seconds})
    if isinstance(res, int):
        return res  # the Gateway could not be reached: only it can set a deadline, so nothing is stored
    if res.status_code == 200:
        body = res.json()
        record = record_from_gateway(
            str(body.get("paused_until") or ""), body.get("duration_seconds"), str(body.get("server_time") or ""), _local_now()
        )
        if record is None:
            return _fail("the server answered with a pause that has no valid deadline; nothing was stored.")
        state.store_pause(record)
        left = remaining_seconds(record, _local_now())
        print(f"Paused until {local_end_time(record):%Y-%m-%d %H:%M} ({format_remaining(left)} left). Jobs in progress finish; no new job is accepted.")
        return 0
    code, details = _flat_error(res)
    if code == "already_paused":
        left = details.get("remaining_seconds")
        when = f" for {format_remaining(left)} more" if isinstance(left, int) else ""
        return _fail(f"this worker is already paused{when}. Run 'resume' first, or wait for it to end.")
    if code in ("invalid_pause_duration", "pause_duration_required"):
        return _fail("the server refused the duration. Use one of: " + ", ".join(DURATION_TOKENS) + ".", 2)
    return _fail(f"the server refused ({_server_error_flat(res)}).")


def cmd_resume(args: argparse.Namespace) -> int:
    res = _authorized("POST", RESUME_PATH)
    if isinstance(res, int):
        return res
    if res.status_code == 200:
        state.clear_pause()
        print("Resumed." if res.json().get("ended") else "No pause was active.")
        return 0
    code, _details = _flat_error(res)
    if code == "pause_set_by_admin":
        return _fail("an administrator paused this worker. Only an administrator can end the pause.")
    return _fail(f"the server refused ({_server_error_flat(res)}).")


def _user_env(name: str) -> str:
    """The value of ``name`` in the user environment (the registry on Windows), or ``""``. Never calls Ollama."""
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, _kind = winreg.QueryValueEx(key, name)
        except OSError:
            return ""
        return value.strip() if isinstance(value, str) else ""
    return os.environ.get(name, "").strip()


def cuda_backend_line(value: str, record: ollama_tuning.TuningRecord) -> str:
    """The "CUDA backend" status line. The origin is named only when a Tuning_Record exists and a value is set."""
    value = value.strip()
    if not value:
        return "CUDA backend: default"
    if record.variables or record.defender_exclusion is not None:
        origin = "set by the installer" if record.variables.get(ollama_tuning.VAR_LLM_LIBRARY) == value else "set by the Owner"
        return f"CUDA backend: {value} ({origin})"
    return f"CUDA backend: {value}"


def owner_use_line(status: dict) -> Optional[str]:
    """The "Ollama in use by the Owner" line from the status file, or ``None`` when the entry is missing or malformed."""
    entry = status.get("owner_use")
    if not isinstance(entry, dict):
        return None
    models = entry.get("models")
    seconds = entry.get("idle_remaining_seconds")
    if not isinstance(models, list) or isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return None
    names = [m for m in models if isinstance(m, str) and m]
    if not names:
        return None
    return f"Ollama in use by the Owner: {', '.join(names)}, {max(0, int(seconds))} s until Pleiades takes the GPU back"


def query_local_api(op: str, timeout: float = 3.0) -> Optional[dict]:
    """The ``result`` of one Local_API operation, or ``None`` when the agent is not running or does not answer."""
    request = json.dumps({"op": op}).encode() + b"\n"
    try:
        if os.name == "nt":
            with open(local_api.pipe_name(), "r+b", buffering=0) as pipe:
                pipe.write(request)
                line = pipe.readline(local_api.MAX_LINE_BYTES)
        else:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect(str(local_api.socket_path()))
                sock.sendall(request)
                line = sock.makefile("rb").readline(local_api.MAX_LINE_BYTES)
        answer = json.loads(line)
    except (OSError, ValueError, AttributeError):
        return None
    result = answer.get("result") if isinstance(answer, dict) and answer.get("ok") else None
    return result if isinstance(result, dict) else None


def _status_json(config: dict) -> int:
    """``status --json``: the Local_API when the agent runs, else ``status.json``. Never a token or a code."""
    live = query_local_api("status")
    source = "local_api" if live is not None else "status_file"
    fields = live if live is not None else state.read_status()
    payload = {
        "registered": True,
        "source": source,
        "running": bool(fields),
        "name": config.get("name"),
        "worker_id": config.get("worker_id"),
        "status": json.loads(doctor.redact(json.dumps(fields or {}), extra=[state.load_token() or ""])),
    }
    print(json.dumps(payload, sort_keys=True))
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    config = state.load_config()
    settings = RuntimeSettings.from_env(config)
    return doctor.run(config, {"ollama": settings.ollama_url, "vllm": settings.vllm_url})


def cmd_status(args: argparse.Namespace) -> int:
    config = state.load_config()
    if not state.load_token():
        if getattr(args, "json", False):
            print(json.dumps({"registered": False}))
        else:
            print("Not registered.")
        return 1
    if getattr(args, "json", False):
        return _status_json(config)
    status = state.read_status()
    record = state.load_pause()
    paused = pause_active(record, _local_now())
    print(f"Name:      {config.get('name')}")
    print(f"Worker id: {config.get('worker_id')}")
    print(f"Server:    {config.get('server_url')}")
    if config.get("owner_email"):
        print(f"Owner:     {config['owner_email']} (use scope: {use_scope_text(config.get('sharing'))})")
    if not status:
        print("State:     not running")
    else:
        label = "paused" if paused else "accepting jobs"
        print(f"State:     {'connected, ' + label if status.get('connected') else 'running, not connected'}")
        print(f"Jobs:      {status.get('active_jobs', 0)} of {status.get('capacity', 0)}")
        print(f"Models:    {', '.join(status.get('models') or []) or 'none'}")
        if status.get("last_error") and not status.get("connected"):
            print(f"Last error: {status['last_error']}")
        owner_line = owner_use_line(status)
        if owner_line:
            print(owner_line)
    print(cuda_backend_line(_user_env(ollama_tuning.VAR_LLM_LIBRARY), ollama_tuning.read_record(ollama_tuning.record_path())))
    if paused and record is not None:
        last_known = "" if status.get("connected") else " (last known: the worker is not connected)"
        left = format_remaining(remaining_seconds(record, _local_now()))
        print(f"Paused:    yes, until {local_end_time(record):%Y-%m-%d %H:%M}, {left} left{last_known}")
    return 0


def cmd_unregister(args: argparse.Namespace) -> int:
    token, config = state.load_token(), state.load_config()
    if not token:
        return _fail("this machine is not registered.")
    if not args.local_only:
        try:
            with _http(config["server_url"]) as client:
                res = client.post(config["server_url"] + UNREGISTER_PATH, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            return _fail(f"could not reach the server ({type(exc).__name__}). Use --local-only to forget the token here.")
        if res.status_code not in (200, 401):
            return _fail(f"the server refused ({_server_error(res)}).")
    state.clear_registration()
    print("Unregistered. The token was removed from this machine.")
    return 0


SERVICE_NAME = "pleiades-worker"  # scheduled task (install.ps1) and systemd unit (install.sh)
SYSTEMD_UNIT = f"/etc/systemd/system/{SERVICE_NAME}.service"


def _run_quiet(command: list[str]) -> bool:
    """Run a service-manager command without echoing its output. ``True`` when it succeeded."""
    try:
        return subprocess.run(command, capture_output=True, check=False, timeout=60, creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _remove_service() -> str:
    """Stop and remove the scheduled task (Windows) or the systemd unit (Linux). Returns a one-line result."""
    if os.name == "nt":
        script = (
            f"$t = Get-ScheduledTask -TaskName '{SERVICE_NAME}' -ErrorAction SilentlyContinue; "
            "if (-not $t) { exit 3 }; "
            f"Stop-ScheduledTask -TaskName '{SERVICE_NAME}' -ErrorAction SilentlyContinue; "
            f"Unregister-ScheduledTask -TaskName '{SERVICE_NAME}' -Confirm:$false"
        )
        try:
            code = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, check=False, timeout=60,
                creationflags=NO_WINDOW,
            ).returncode
        except (OSError, subprocess.SubprocessError):
            return f"could not remove the scheduled task '{SERVICE_NAME}'"
        if code == 3:
            return f"no scheduled task '{SERVICE_NAME}' found"
        return f"scheduled task '{SERVICE_NAME}' removed" if code == 0 else f"could not remove the scheduled task '{SERVICE_NAME}'"
    if not os.path.exists(SYSTEMD_UNIT):
        return f"no systemd unit '{SERVICE_NAME}' found"
    _run_quiet(["systemctl", "disable", "--now", f"{SERVICE_NAME}.service"])
    try:
        os.remove(SYSTEMD_UNIT)
    except OSError:
        return f"could not remove {SYSTEMD_UNIT} (run as root)"
    _run_quiet(["systemctl", "daemon-reload"])
    return f"systemd unit '{SERVICE_NAME}' removed"


def cmd_uninstall(args: argparse.Namespace) -> int:
    """Remove the background service and, unless ``--keep-state``, the local state. The server is not contacted."""
    print(_remove_service() + ".")
    directory = state.state_dir()
    if args.keep_state:
        print(f"Local state kept in {directory}.")
        return 0
    if not directory.exists():
        print("No local state found.")
        return 0
    resolved = directory.resolve()
    if resolved == Path(resolved.anchor) or resolved == Path.home().resolve():
        return _fail(f"refusing to delete {directory}.")
    try:
        shutil.rmtree(directory)
    except OSError as exc:
        return _fail(f"could not remove {directory} ({type(exc).__name__}).")
    print(f"Local state removed ({directory}). The server still lists this worker until an administrator revokes it.")
    return 0


BENCHMARK_PATH = "/pleiades/worker/benchmarks"
IDLE_WAIT_SECONDS = 30


def _wait_for_idle() -> bool:
    """With an agent running here, wait until it has no job in progress. ``True`` when the machine is idle."""
    deadline = time.monotonic() + IDLE_WAIT_SECONDS
    while True:
        status = state.read_status()
        if not status or not status.get("active_jobs"):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1)


def _print_benchmark(report: BenchmarkReport) -> None:
    print(f"Model {report.model} on {report.runtime}")
    print("conc  tokens/s  ttft p50 ms  ttft p95 ms  vram GB")
    for row in report.levels:
        if not row.fits:
            free = "unknown" if row.peak_vram_gb is None else f"{row.peak_vram_gb} GB free"
            print(f"{row.concurrency:>4}  does not fit ({free})")
            continue
        vram = "-" if row.peak_vram_gb is None else f"{row.peak_vram_gb:.2f}"
        print(f"{row.concurrency:>4}  {row.tokens_per_second:>8.2f}  {row.ttft_p50_ms:>11.1f}  {row.ttft_p95_ms:>11.1f}  {vram:>7}")
    for skipped in report.skipped:
        print(f"{skipped['concurrency']:>4}  not sustained ({skipped['code']})")


def cmd_benchmark(args: argparse.Namespace) -> int:
    try:
        levels = tuple(int(part) for part in args.levels.split(",") if part.strip())
    except ValueError:
        return _fail("--levels must be a comma separated list of integers, for example 1,4,16.")
    if not levels or min(levels) < 1:
        return _fail("--levels needs at least one level, and each level must be 1 or more.")
    token, config = state.load_token(), state.load_config()
    settings = RuntimeSettings.from_env(config)
    try:
        registry = build_registry(settings)
        adapter = registry.resolve(args.model)
    except ValueError:  # a runtime name the registry does not list (for example ``llamacpp``): only the GGUF models remain
        registry, adapter = None, None
    llama = None
    if adapter is None or not (hasattr(adapter, "stream_chat") or hasattr(adapter, "astream_chat")):
        llama = llamacpp_target(state.state_dir() / "llamacpp", args.model)  # a GGUF model the Worker installed itself
        if llama is None:
            return _fail(f"model '{args.model}' is not served by a local runtime.")
    elif registry is not None:
        report_security = security_reports(settings, registry)["runtimes"].get(adapter.name, {})
        if settings.mode == "strict" and not report_security.get("ok", False):
            return _fail(f"the {adapter.name} runtime is not safe to use ({'; '.join(report_security.get('issues') or [])}).")
    if not _wait_for_idle():
        return _fail("the worker has jobs in progress. Try again when it is idle.")
    try:
        with state.benchmark_lock():  # a running agent accepts no job while the lock exists
            if not _wait_for_idle():
                return _fail("the worker has jobs in progress. Try again when it is idle.")
            progress = lambda message: print(message, file=sys.stderr)  # noqa: E731
            if llama is not None:
                report = asyncio.run(
                    run_llamacpp_benchmark(
                        llama, args.model, settings, levels=levels, prompt_count=args.prompts, max_tokens=args.max_tokens, progress=progress
                    )
                )
            else:
                report = asyncio.run(
                    run_benchmark(
                        adapter, args.model, levels=levels, prompt_count=args.prompts, max_tokens=args.max_tokens, progress=progress
                    )
                )
    except BenchmarkError as exc:
        return _fail(f"the benchmark failed ({exc.code}).")
    _print_benchmark(report)
    if args.no_upload or not token or not config.get("server_url"):
        return 0
    try:
        with _http(config["server_url"], timeout=30) as client:
            res = client.post(
                config["server_url"] + BENCHMARK_PATH, json=report.as_payload(), headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.HTTPError as exc:
        return _fail(f"the result could not be sent to the server ({type(exc).__name__}).")
    if res.status_code != 201:
        return _fail(f"the server refused the result ({_server_error(res)}).")
    print("Result sent to the server.")
    return 0


def cmd_default_runtime(args: argparse.Namespace) -> int:
    if state.set_default_runtime(args.runtime):
        print(f"Local runtime set to {args.runtime}.")
    else:
        print(f"Local runtime kept as {state.load_config().get('runtime')}.")
    return 0


def cmd_runtime(args: argparse.Namespace) -> int:
    """``runtime install llamacpp``: install the pinned, hash-verified llama.cpp build for this machine's NVIDIA driver."""
    from runtimes.llamacpp_install import InstallError
    from runtimes.llamacpp_setup import SetupRefused, install_llamacpp

    root = Path(args.root) if args.root else state.state_dir() / "llamacpp"
    variant = getattr(args, "variant", None)
    try:
        print(f"Installing llama.cpp ({'build ' + variant if variant else 'pinned build'}, SHA-256 checked) ...")
        version = install_llamacpp(root, variant=variant) if variant else install_llamacpp(root)
    except SetupRefused as exc:
        return _fail(f"llama.cpp was not installed: {exc}.")
    except (InstallError, OSError) as exc:
        return _fail(f"llama.cpp was not installed ({getattr(exc, 'code', 'install_failed')}): {exc}. The worker keeps using the runtimes it detects.")
    print(f"llama.cpp {version.name} is installed in {version.parent.parent}.")
    return 0


def _name_value(items: Optional[list[str]]) -> dict[str, str]:
    """``NAME=VALUE`` arguments to a dict. An argument without ``=`` is ignored."""
    pairs: dict[str, str] = {}
    for item in items or []:
        name, sep, value = item.partition("=")
        if sep and name:
            pairs[name] = value
    return pairs


def cmd_tuning_plan(args: argparse.Namespace) -> int:
    """Hidden, used by the Installer: print the Variable_Plan as JSON. No other I/O."""
    prefer = ollama_tuning.prefer_cuda_v12(args.capabilities or [], args.cuda_v12 == "yes")
    plan = ollama_tuning.build_variable_plan(prefer, _name_value(args.existing), args.gpus)
    rule = ollama_tuning.BACKEND_RULE
    print(
        json.dumps(
            {
                "prefer_cuda_v12": prefer,
                "write": plan.write,
                "kept": plan.kept,
                "backend_rule": {
                    "min_compute_capability": f"{rule.min_compute_capability[0]}.{rule.min_compute_capability[1]}",
                    "measured_ollama_version": rule.measured_ollama_version,
                    "backend": rule.backend,
                },
            }
        )
    )
    return 0


def cmd_tuning_probe_verdict(args: argparse.Namespace) -> int:
    """Hidden, used by the Installer: ``within`` or ``above`` the First_Chunk_Limit for a measured time."""
    verdict = ollama_tuning.first_chunk_verdict(args.seconds)
    print(json.dumps({"verdict": verdict, "limit_seconds": ollama_tuning.FIRST_CHUNK_LIMIT_SECONDS}))
    return 0


def cmd_tuning_record(args: argparse.Namespace) -> int:
    """Hidden, used by the Installer: read and change the Tuning_Record."""
    path = Path(args.path) if args.path else ollama_tuning.record_path()
    record = ollama_tuning.read_record(path)
    if args.action == "add":
        if not args.name or args.value is None:
            return _fail("'add' needs NAME and VALUE.")
        record = dataclasses.replace(record, variables={**record.variables, args.name: args.value})
        ollama_tuning.write_record(path, record)
    elif args.action == "remove-matching":
        current = _name_value(args.current)
        removed = {k: v for k, v in record.variables.items() if current.get(k) == v}
        changed = {k: v for k, v in record.variables.items() if k not in removed}
        record = dataclasses.replace(record, variables=changed, previous={k: v for k, v in record.previous.items() if k in changed})
        ollama_tuning.write_record(path, record)
        print(json.dumps({"removed": removed, "changed": changed}))
        return 0
    elif args.action == "set-defender":
        if not args.name:
            return _fail("'set-defender' needs the excluded folder.")
        record = dataclasses.replace(record, defender_exclusion=args.name)
        ollama_tuning.write_record(path, record)
    elif args.action == "clear-defender":
        record = dataclasses.replace(record, defender_exclusion=None)
        ollama_tuning.write_record(path, record)
    elif args.action == "delete":
        path.unlink(missing_ok=True)
        return 0
    print(json.dumps(record.to_json()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pleiades-worker", description="Pleiades worker agent.")
    # No help= on the hidden commands keeps them out of the list; the metavar keeps them out of the usage line.
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")
    plan = sub.add_parser("tuning-plan")
    plan.add_argument("--capabilities", nargs="*", default=[])
    plan.add_argument("--cuda-v12", choices=("yes", "no"), default="no")
    plan.add_argument("--gpus", type=int, default=0)
    plan.add_argument("--existing", nargs="*", default=[], metavar="NAME=VALUE")
    plan.add_argument("--json", action="store_true")
    plan.set_defaults(func=cmd_tuning_plan)
    verdict = sub.add_parser("tuning-probe-verdict")
    verdict.add_argument("--seconds", type=float, required=True)
    verdict.set_defaults(func=cmd_tuning_probe_verdict)
    record = sub.add_parser("tuning-record")
    record.add_argument("action", choices=("show", "add", "remove-matching", "set-defender", "clear-defender", "delete"))
    record.add_argument("name", nargs="?")
    record.add_argument("value", nargs="?")
    record.add_argument("--current", nargs="*", default=[], metavar="NAME=VALUE")
    record.add_argument("--path")
    record.set_defaults(func=cmd_tuning_record)
    reg = sub.add_parser("register", help="exchange a registration code for a worker token")
    reg.add_argument("--server", help="worker port URL, e.g. http://host:4001")
    reg.add_argument("--code", help="registration code (pld_rc_...); default: the PLEIADES_CODE environment variable")
    reg.add_argument("--name", help="worker name (default: the machine name)")
    reg.add_argument("--use-scope", choices=USE_SCOPES, help="personal worker: who may use it, the owner only (default) or the whole cluster with you first")
    reg.add_argument("--personal", action="store_true", help="make this your own GPU: get the code with your key (PLEIADES_API_KEY)")
    reg.add_argument("--client-url", help="client port URL for --personal, e.g. http://host:4000")
    reg.set_defaults(func=cmd_register)
    scope = sub.add_parser("use-scope", help="personal worker: who may use it, the owner only or the whole cluster with you first")
    scope.add_argument("scope", choices=USE_SCOPES)
    scope.set_defaults(func=cmd_use_scope)
    alloc = sub.add_parser("allocation", help="personal worker: show or accept the models an administrator asked for")
    alloc.add_argument("action", choices=("show", "accept", "set"), nargs="?", default="show")
    alloc.add_argument("models", nargs="?", help="with 'set': model names separated by commas")
    alloc.set_defaults(func=cmd_allocation)
    bench = sub.add_parser("benchmark", help="measure a model on the local runtime and send the result to the server")
    bench.add_argument("model", help="model name as the local runtime lists it")
    bench.add_argument("--levels", default="1,4,16", help="concurrency levels, comma separated (default: 1,4,16)")
    bench.add_argument("--prompts", type=int, help="use only the first N fixed prompts (shorter run)")
    bench.add_argument("--max-tokens", type=int, help="limit of generated tokens per request (default: from the prompt set)")
    bench.add_argument("--no-upload", action="store_true", help="only print the result")
    bench.set_defaults(func=cmd_benchmark)
    runtime_cmd = sub.add_parser("runtime", help="install the llama.cpp runtime (the default runtime of the worker)")
    runtime_cmd.add_argument("action", choices=("install",))
    runtime_cmd.add_argument("name", choices=("llamacpp",))
    runtime_cmd.add_argument("--root", help="install folder (default: <state folder>/llamacpp)")
    runtime_cmd.add_argument("--variant", help="install a named build of the pin file side by side (default: the official build)")
    runtime_cmd.set_defaults(func=cmd_runtime)
    default_runtime = sub.add_parser("default-runtime", help="use this runtime unless one was already chosen (used by the installer)")
    default_runtime.add_argument("runtime", choices=("auto", "ollama", "vllm"))
    default_runtime.set_defaults(func=cmd_default_runtime)
    sub.add_parser("run", help="connect to the server and run jobs").set_defaults(func=cmd_run)
    pause = sub.add_parser("pause", help="pause the supply of this GPU to the cluster for a fixed time")
    pause.add_argument("--for", dest="duration", metavar="|".join(DURATION_TOKENS), help="how long: " + ", ".join(DURATION_TOKENS))
    pause.set_defaults(func=cmd_pause)
    sub.add_parser("resume", help="end the pause now").set_defaults(func=cmd_resume)
    status_cmd = sub.add_parser("status", help="show the local state")
    status_cmd.add_argument("--json", action="store_true", help="print the state as one JSON object")
    status_cmd.set_defaults(func=cmd_status)
    sub.add_parser("doctor", help="check the GPU, the runtimes, the certificate trust and the gateway").set_defaults(func=cmd_doctor)
    unreg = sub.add_parser("unregister", help="revoke the token and forget this registration")
    unreg.add_argument("--local-only", action="store_true", help="only delete the local token")
    unreg.set_defaults(func=cmd_unregister)
    unins = sub.add_parser("uninstall", help="remove the background service and the local state")
    unins.add_argument("--keep-state", action="store_true", help="keep the token and settings on this machine")
    unins.set_defaults(func=cmd_uninstall)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    force_loopback_no_proxy()  # the corporate proxy is for the server only, never for the local runtime
    try:
        return int(args.func(args) or 0)
    except InsecureServerUrlError as exc:  # refuse before any token or code leaves the machine
        return _fail(str(exc))

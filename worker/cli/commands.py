"""Command line of the worker: ``register``, ``run``, ``pause``, ``resume``, ``status``, ``unregister``."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import platform
import signal
import socket
import sys
import time
from typing import Optional

import httpx

from . import state
from .agent import Agent, FatalError, RuntimeSettings, build_registry, security_reports
from .benchmark import BenchmarkError, BenchmarkReport, run_benchmark
from .proxy import force_loopback_no_proxy, server_proxy_url

REGISTER_PATH = "/pleiades/worker/register"
UNREGISTER_PATH = "/pleiades/worker/unregister"
SHARING_PATH = "/pleiades/worker/sharing"
ALLOCATION_PATH = "/pleiades/worker/allocation"
PERSONAL_CODE_PATH = "/v1/pleiades/workers/registration-code"


def _http(server_url: str, timeout: float = 20) -> httpx.Client:
    # Only the server is contacted here, through the corporate proxy when the environment names one.
    return httpx.Client(timeout=timeout, trust_env=False, proxy=server_proxy_url(server_url))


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
    code = args.code or os.environ.get("PLEIADES_REGISTRATION_CODE", "")
    server = (args.server or os.environ.get("PLEIADES_SERVER_URL", "")).rstrip("/")
    if args.personal and not code:
        # The GPU of the person who runs this command: the code comes from the client port, with the personal key.
        issued = _personal_code(args)
        if isinstance(issued, int):
            return issued
        code = issued
    if not code or not server:
        return _fail("--server and --code are required (or PLEIADES_SERVER_URL and PLEIADES_REGISTRATION_CODE).")
    name = args.name or socket.gethostname()
    payload = {"code": code, "name": name, "os": platform.system()}
    if args.sharing:
        payload["sharing"] = args.sharing
    try:
        with _http(server) as client:
            res = client.post(server + REGISTER_PATH, json=payload)
    except httpx.HTTPError as exc:
        return _fail(f"could not reach the server ({type(exc).__name__}).")
    if res.status_code != 201:
        return _fail(f"registration refused ({_server_error(res)}).")
    data = res.json()
    state.save_token(data["token"])
    config = {"server_url": server, "worker_id": data["worker_id"], "name": data["name"], "paused": False}
    if data.get("owner_email"):
        config["owner_email"] = data["owner_email"]
        config["sharing"] = data.get("sharing")
    state.save_config(config)
    print(f"Registered as '{data['name']}' ({data['worker_id']}). The token is stored in {state.state_dir() / state.TOKEN_FILE}.")
    if data.get("owner_email"):
        print(f"Personal worker of {data['owner_email']}, sharing: {data.get('sharing')}.")
    elif args.sharing == "private":
        print("This code is not personal, so the worker serves the cluster (shared).")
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


def cmd_sharing(args: argparse.Namespace) -> int:
    res = _authorized("POST", SHARING_PATH, json={"sharing": args.mode})
    if isinstance(res, int):
        return res
    if res.status_code != 200:
        return _fail(f"the server refused ({_server_error(res)}).")
    state.update_config(sharing=args.mode)
    print("Sharing: private. Only you are served." if args.mode == "private" else "Sharing: shared. The cluster is served too.")
    return 0


def cmd_allocation(args: argparse.Namespace) -> int:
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
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    token, config = state.load_token(), state.load_config()
    if not token or not config.get("server_url"):
        return _fail("this machine is not registered. Run 'register' first.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = RuntimeSettings.from_env(config)
    agent = Agent(config["server_url"], token, config.get("name") or socket.gethostname(), settings, config.get("worker_id"))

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


def _set_paused(paused: bool) -> int:
    if not state.load_token():
        return _fail("this machine is not registered.")
    state.update_config(paused=paused)
    print("Paused. Jobs in progress finish; no new job is accepted." if paused else "Resumed.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    config = state.load_config()
    if not state.load_token():
        print("Not registered.")
        return 1
    status = state.read_status()
    paused = bool(config.get("paused"))
    print(f"Name:      {config.get('name')}")
    print(f"Worker id: {config.get('worker_id')}")
    print(f"Server:    {config.get('server_url')}")
    if config.get("owner_email"):
        print(f"Owner:     {config['owner_email']} (sharing: {config.get('sharing') or 'private'})")
    if not status:
        print("State:     not running")
    else:
        label = "paused" if paused else "accepting jobs"
        print(f"State:     {'connected, ' + label if status.get('connected') else 'running, not connected'}")
        print(f"Jobs:      {status.get('active_jobs', 0)} of {status.get('capacity', 0)}")
        print(f"Models:    {', '.join(status.get('models') or []) or 'none'}")
        if status.get("last_error") and not status.get("connected"):
            print(f"Last error: {status['last_error']}")
    if not status and paused:
        print("Paused:    yes (applies when the worker runs)")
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
    registry = build_registry(settings)
    adapter = registry.resolve(args.model)
    if adapter is None or not hasattr(adapter, "astream_chat"):
        return _fail(f"model '{args.model}' is not served by a local runtime.")
    report_security = security_reports(settings, registry)["runtimes"].get(adapter.name, {})
    if settings.mode == "strict" and not report_security.get("ok", False):
        return _fail(f"the {adapter.name} runtime is not safe to use ({'; '.join(report_security.get('issues') or [])}).")
    if not _wait_for_idle():
        return _fail("the worker has jobs in progress. Try again when it is idle.")
    try:
        with state.benchmark_lock():  # a running agent accepts no job while the lock exists
            if not _wait_for_idle():
                return _fail("the worker has jobs in progress. Try again when it is idle.")
            report = asyncio.run(
                run_benchmark(
                    adapter,
                    args.model,
                    levels=levels,
                    prompt_count=args.prompts,
                    max_tokens=args.max_tokens,
                    progress=lambda message: print(message, file=sys.stderr),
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pleiades-worker", description="Pleiades worker agent.")
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register", help="exchange a registration code for a worker token")
    reg.add_argument("--server", help="worker port URL, e.g. http://host:4001")
    reg.add_argument("--code", help="registration code (pld_rc_...)")
    reg.add_argument("--name", help="worker name (default: the machine name)")
    reg.add_argument("--sharing", choices=("private", "shared"), help="personal worker: serve only you (default) or the cluster too")
    reg.add_argument("--personal", action="store_true", help="make this your own GPU: get the code with your key (PLEIADES_API_KEY)")
    reg.add_argument("--client-url", help="client port URL for --personal, e.g. http://host:4000")
    reg.set_defaults(func=cmd_register)
    share = sub.add_parser("sharing", help="personal worker: serve only you (private) or the cluster too (shared)")
    share.add_argument("mode", choices=("private", "shared"))
    share.set_defaults(func=cmd_sharing)
    alloc = sub.add_parser("allocation", help="personal worker: show or accept the models an administrator asked for")
    alloc.add_argument("action", choices=("show", "accept"), nargs="?", default="show")
    alloc.set_defaults(func=cmd_allocation)
    bench = sub.add_parser("benchmark", help="measure a model on the local runtime and send the result to the server")
    bench.add_argument("model", help="model name as the local runtime lists it")
    bench.add_argument("--levels", default="1,4,16", help="concurrency levels, comma separated (default: 1,4,16)")
    bench.add_argument("--prompts", type=int, help="use only the first N fixed prompts (shorter run)")
    bench.add_argument("--max-tokens", type=int, help="limit of generated tokens per request (default: from the prompt set)")
    bench.add_argument("--no-upload", action="store_true", help="only print the result")
    bench.set_defaults(func=cmd_benchmark)
    sub.add_parser("run", help="connect to the server and run jobs").set_defaults(func=cmd_run)
    sub.add_parser("pause", help="stop accepting new jobs").set_defaults(func=lambda a: _set_paused(True))
    sub.add_parser("resume", help="accept jobs again").set_defaults(func=lambda a: _set_paused(False))
    sub.add_parser("status", help="show the local state").set_defaults(func=cmd_status)
    unreg = sub.add_parser("unregister", help="revoke the token and forget this registration")
    unreg.add_argument("--local-only", action="store_true", help="only delete the local token")
    unreg.set_defaults(func=cmd_unregister)
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    force_loopback_no_proxy()  # the corporate proxy is for the server only, never for the local runtime
    return int(args.func(args) or 0)

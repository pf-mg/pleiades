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
from typing import Optional

import httpx

from . import state
from .agent import Agent, FatalError, RuntimeSettings
from .proxy import force_loopback_no_proxy, server_proxy_url

REGISTER_PATH = "/pleiades/worker/register"
UNREGISTER_PATH = "/pleiades/worker/unregister"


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
    if not code or not server:
        return _fail("--server and --code are required (or PLEIADES_SERVER_URL and PLEIADES_REGISTRATION_CODE).")
    name = args.name or socket.gethostname()
    try:
        with _http(server) as client:
            res = client.post(server + REGISTER_PATH, json={"code": code, "name": name, "os": platform.system()})
    except httpx.HTTPError as exc:
        return _fail(f"could not reach the server ({type(exc).__name__}).")
    if res.status_code != 201:
        return _fail(f"registration refused ({_server_error(res)}).")
    data = res.json()
    state.save_token(data["token"])
    state.save_config({"server_url": server, "worker_id": data["worker_id"], "name": data["name"], "paused": False})
    print(f"Registered as '{data['name']}' ({data['worker_id']}). The token is stored in {state.state_dir() / state.TOKEN_FILE}.")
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pleiades-worker", description="Pleiades worker agent.")
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register", help="exchange a registration code for a worker token")
    reg.add_argument("--server", help="worker port URL, e.g. http://host:4001")
    reg.add_argument("--code", help="registration code (pld_rc_...)")
    reg.add_argument("--name", help="worker name (default: the machine name)")
    reg.set_defaults(func=cmd_register)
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

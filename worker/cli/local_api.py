"""The Local_API of the Worker: a local control channel with ``status``, ``models``, ``pause`` and ``resume``.

It is a named pipe on Windows and a Unix socket on Linux, never a TCP port. Only the user that runs the Worker (and
SYSTEM, on Windows) can connect: the pipe has a protected ACL and the socket has mode 0600 (0660 in system mode).

The protocol is one JSON object per line. A request is ``{"op": "status"}``, ``{"op": "models"}``,
``{"op": "pause", "duration": "1h"}`` or ``{"op": "resume"}``. An answer is ``{"ok": true, "result": ...}`` or
``{"ok": false, "error": "<code>"}``. The answer never holds a token, a prompt or an answer of a model.

The transport is injectable (``Transport``): tests serve the same handler through an in-memory transport.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional, Protocol

from . import state
from .pause import (
    DURATION_TOKENS,
    parse_duration_token,
    pause_active,
    record_from_gateway,
    remaining_seconds,
)

logger = logging.getLogger("pleiades.worker")

PIPE_NAME = r"\\.\pipe\pleiades-worker"
SOCKET_NAME = "pleiades-worker.sock"
SYSTEM_SOCKET = "/run/pleiades-worker/api.sock"
SOCKET_ENV = "PLEIADES_WORKER_API"  # overrides the path of the socket (and the name of the pipe)
MAX_LINE_BYTES = 64 * 1024
READ_TIMEOUT_SECONDS = 5.0
OPERATION_TIMEOUT_SECONDS = 30.0
MAX_CONNECTIONS = 8
OPERATIONS = ("status", "models", "pause", "resume")

Handler = Callable[[bytes], Awaitable[bytes]]


class Backend(Protocol):
    """What the Local_API reads and does. The agent provides it (``AgentBackend``); tests provide a fake."""

    def status(self) -> dict[str, Any]: ...

    def models(self) -> list[dict[str, Any]]: ...

    async def pause(self, seconds: int) -> dict[str, Any]: ...

    async def resume(self) -> dict[str, Any]: ...


class ApiError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Transport(Protocol):
    async def start(self, handler: Handler) -> None: ...

    async def close(self) -> None: ...


# -- requests ----------------------------------------------------------------------------
async def handle_line(backend: Backend, line: bytes) -> bytes:
    """Answer one request line. Any failure becomes an ``{"ok": false}`` answer, never an exception."""
    try:
        result = await _dispatch(backend, line)
        answer: dict[str, Any] = {"ok": True, "result": result}
    except ApiError as exc:
        answer = {"ok": False, "error": exc.code}
    except Exception:  # noqa: BLE001 - the channel must keep answering
        logger.exception("local api operation failed")
        answer = {"ok": False, "error": "internal_error"}
    return json.dumps(answer, separators=(",", ":")).encode() + b"\n"


async def _dispatch(backend: Backend, line: bytes) -> Any:
    if len(line) > MAX_LINE_BYTES:
        raise ApiError("request_too_large")
    try:
        request = json.loads(line)
    except ValueError:
        raise ApiError("invalid_request") from None
    if not isinstance(request, dict) or not isinstance(request.get("op"), str):
        raise ApiError("invalid_request")
    op = request["op"]
    if op == "status":
        return backend.status()
    if op == "models":
        return backend.models()
    if op == "pause":
        seconds = parse_duration_token(request.get("duration"))
        if seconds is None:
            raise ApiError("invalid_pause_duration")
        return await backend.pause(seconds)
    if op == "resume":
        return await backend.resume()
    raise ApiError("unknown_operation")


class LocalApi:
    """The Local_API on a transport."""

    def __init__(self, backend: Backend, transport: Transport) -> None:
        self._backend = backend
        self._transport = transport

    async def start(self) -> None:
        await self._transport.start(self._handle)

    async def close(self) -> None:
        await self._transport.close()

    async def _handle(self, line: bytes) -> bytes:
        return await handle_line(self._backend, line)


# -- the agent as a backend --------------------------------------------------------------
class AgentBackend:
    """Reads the state of a running ``Agent`` and sets the pause through the Gateway, which sets every deadline."""

    def __init__(self, agent: Any, gateway: Optional[Callable[[str, dict[str, Any]], Any]] = None) -> None:
        self._agent = agent
        self._gateway = gateway or _gateway_call

    def status(self) -> dict[str, Any]:
        agent = self._agent
        record = state.load_pause()
        now = agent._wall_clock()
        paused = pause_active(record, now)
        return {
            "connected": agent._connected_since is not None,
            "name": agent.name,
            "worker_id": agent.worker_id,
            "version": _agent_version(),
            "active_jobs": len(agent._jobs),
            "capacity": agent._capacity(),
            "models": sorted(agent._announced),
            "paused": paused,
            "pause_remaining_seconds": remaining_seconds(record, now) if paused and record is not None else 0,
            "last_error": agent._last_error,
        }

    def models(self) -> list[dict[str, Any]]:
        return [{"name": name, "runtime": runtime} for name, runtime in sorted(self._agent._announced.items())]

    async def pause(self, seconds: int) -> dict[str, Any]:
        status, body = await asyncio.to_thread(self._gateway, "pause", {"duration_seconds": seconds})
        if status != 200:
            raise ApiError(str(body.get("error") or "server_refused"))
        record = record_from_gateway(
            str(body.get("paused_until") or ""), body.get("duration_seconds"), str(body.get("server_time") or ""),
            self._agent._wall_clock(),
        )  # fmt: skip
        if record is None:
            raise ApiError("invalid_pause_answer")
        state.store_pause(record)
        self._agent._last_capacity = None  # tell the Gateway the new capacity on the next control tick
        return self.status()

    async def resume(self) -> dict[str, Any]:
        status, body = await asyncio.to_thread(self._gateway, "resume", {})
        if status != 200:
            raise ApiError(str(body.get("error") or "server_refused"))
        state.clear_pause()
        self._agent._last_capacity = None
        return {**self.status(), "ended": bool(body.get("ended"))}


def _agent_version() -> str:
    from . import agent  # late: the agent module imports this one

    return agent.VERSION


def _gateway_call(action: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """POST to the pause or resume route of the Gateway. Returns ``(status, flat body)``; no output, no exit code."""
    import httpx

    from . import commands

    token, config = state.load_token(), state.load_config()
    if not token or not config.get("server_url"):
        return 0, {"error": "not_registered"}
    path = commands.PAUSE_PATH if action == "pause" else commands.RESUME_PATH
    try:
        with commands._http(config["server_url"]) as client:
            res = client.post(config["server_url"] + path, headers={"Authorization": f"Bearer {token}"}, json=body or None)
    except httpx.HTTPError:
        return 0, {"error": "server_unreachable"}
    try:
        data = res.json()
    except ValueError:
        data = {}
    return res.status_code, data if isinstance(data, dict) else {}


# -- Unix socket --------------------------------------------------------------------------
def socket_path(system: bool = False) -> Path:
    override = os.environ.get(SOCKET_ENV)
    if override:
        return Path(override)
    if system:
        return Path(SYSTEM_SOCKET)
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return (Path(runtime) if runtime else state.state_dir()) / SOCKET_NAME


class UnixSocketTransport:
    """A Unix socket. ``mode`` is 0600 (user mode); system mode uses 0660 and a group."""

    def __init__(self, path: Path, mode: int = 0o600, group: Optional[str] = None) -> None:
        self.path = Path(path)
        self.mode = mode
        self.group = group
        self._server: Optional[asyncio.AbstractServer] = None
        self._open = 0

    async def start(self, handler: Handler) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.path.unlink()  # a socket left by a process that did not stop
        except FileNotFoundError:
            pass

        async def connected(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await _serve_stream(reader, writer, handler, self)

        previous = os.umask(0o177)  # the socket never exists with wider access than 0600
        try:
            self._server = await asyncio.start_unix_server(connected, path=str(self.path), limit=MAX_LINE_BYTES)
        finally:
            os.umask(previous)
        if self.group:
            import grp

            os.chown(self.path, -1, grp.getgrnam(self.group).gr_gid)
        os.chmod(self.path, self.mode)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


async def _serve_stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, handler: Handler, owner: Any) -> None:
    if owner._open >= MAX_CONNECTIONS:
        writer.close()
        return
    owner._open += 1
    try:
        try:
            line = await asyncio.wait_for(reader.readline(), READ_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, ValueError, asyncio.LimitOverrunError):
            return
        if not line.strip():
            return
        writer.write(await asyncio.wait_for(handler(line), OPERATION_TIMEOUT_SECONDS))
        await writer.drain()
    except (asyncio.TimeoutError, ConnectionError):
        pass
    finally:
        owner._open -= 1
        writer.close()


# -- Windows named pipe -------------------------------------------------------------------
def pipe_name() -> str:
    override = os.environ.get(SOCKET_ENV)
    return override if override and override.startswith("\\\\.\\pipe\\") else PIPE_NAME


class NamedPipeTransport:
    """A named pipe whose ACL allows only the current user and SYSTEM. It refuses remote clients.

    The pipe is served by threads that call ``CreateNamedPipeW`` with a protected security descriptor; each client
    gets its own instance, so a client that does not answer never blocks the others.
    """

    def __init__(self, name: str = PIPE_NAME) -> None:
        self.name = name
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._handler: Optional[Handler] = None
        self._stopping = threading.Event()
        self._handles: set[int] = set()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._first = threading.Event()
        self._first_error: Optional[OSError] = None
        self._active = 0

    async def start(self, handler: Handler) -> None:
        self._loop = asyncio.get_running_loop()
        self._handler = handler
        self._thread = threading.Thread(target=self._accept_loop, name="pleiades-local-api", daemon=True)
        self._thread.start()
        await asyncio.to_thread(self._first.wait, 10)
        if self._first_error is not None:
            raise self._first_error

    async def close(self) -> None:
        # Closing a synchronous handle while another thread waits on it blocks, so the waiting ConnectNamedPipe is woken
        # first by a short connection; the accept thread then closes its own handle and leaves.
        self._stopping.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            await asyncio.to_thread(_wake_pipe, self.name)
            await asyncio.to_thread(thread.join, 5)

    # The thread side ------------------------------------------------------------------
    def _accept_loop(self) -> None:
        first = True
        while not self._stopping.is_set():
            try:
                handle = _create_pipe(self.name, first)
            except OSError as exc:
                if first:
                    self._first_error = exc
                    self._first.set()
                else:
                    logger.warning("local api pipe could not be created (%s)", exc)
                return
            if first:
                first = False
                self._first.set()
            with self._lock:
                self._handles.add(handle)
            if not _connect_pipe(handle) or self._stopping.is_set():
                self._release(handle)
                continue
            with self._lock:
                busy = self._active >= MAX_CONNECTIONS
                if not busy:
                    self._active += 1
            if busy:
                self._release(handle)
                continue
            threading.Thread(target=self._serve, args=(handle,), name="pleiades-local-api-client", daemon=True).start()

    def _serve(self, handle: int) -> None:
        try:
            line = _read_line(handle)
            if line and self._loop is not None and self._handler is not None:
                future = asyncio.run_coroutine_threadsafe(self._handler(line), self._loop)
                _write_all(handle, future.result(OPERATION_TIMEOUT_SECONDS))
        except Exception:  # noqa: BLE001 - one client never stops the channel
            pass
        finally:
            with self._lock:
                self._active -= 1
            self._release(handle, flush=True)

    def _release(self, handle: int, flush: bool = False) -> None:
        with self._lock:
            if handle not in self._handles:
                return
            self._handles.discard(handle)
        _close_pipe(handle, flush=flush)


def _wake_pipe(name: str) -> None:
    try:
        with open(name, "r+b", buffering=0):
            pass
    except OSError:
        pass


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _HANDLE = ctypes.c_void_p
    _INVALID = ctypes.c_void_p(-1).value

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", wintypes.BOOL)]

    _k32.CreateNamedPipeW.restype = _HANDLE
    _k32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(_SecurityAttributes),
    ]  # fmt: skip
    _k32.ConnectNamedPipe.argtypes = [_HANDLE, ctypes.c_void_p]
    _k32.ReadFile.argtypes = [_HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _k32.WriteFile.argtypes = [_HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _k32.FlushFileBuffers.argtypes = [_HANDLE]
    _k32.DisconnectNamedPipe.argtypes = [_HANDLE]
    _k32.CloseHandle.argtypes = [_HANDLE]
    _k32.GetCurrentProcess.restype = _HANDLE
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _adv.OpenProcessToken.argtypes = [_HANDLE, wintypes.DWORD, ctypes.POINTER(_HANDLE)]
    _adv.GetTokenInformation.argtypes = [_HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    _adv.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
    ]  # fmt: skip

    _PIPE_ACCESS_DUPLEX = 0x3
    _FIRST_INSTANCE = 0x00080000
    _PIPE_MODE = 0x0 | 0x0 | 0x0 | 0x8  # byte stream, blocking, REJECT_REMOTE_CLIENTS
    _UNLIMITED = 255
    _ERROR_PIPE_CONNECTED = 535

    def current_user_sid() -> str:
        token = _HANDLE()
        if not _adv.OpenProcessToken(_k32.GetCurrentProcess(), 0x8, ctypes.byref(token)):  # TOKEN_QUERY
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            size = wintypes.DWORD()
            _adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
            buffer = ctypes.create_string_buffer(size.value)
            if not _adv.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            sid_ptr = ctypes.c_void_p.from_buffer(buffer).value  # TOKEN_USER starts with the SID pointer
            text = wintypes.LPWSTR()
            if not _adv.ConvertSidToStringSidW(sid_ptr, ctypes.byref(text)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                return str(text.value)
            finally:
                _k32.LocalFree(ctypes.cast(text, ctypes.c_void_p))
        finally:
            _k32.CloseHandle(token)

    def pipe_sddl() -> str:
        """Protected ACL: full access for SYSTEM and for the current user, nothing for anyone else."""
        return f"D:P(A;;GA;;;SY)(A;;GA;;;{current_user_sid()})"

    def _create_pipe(name: str, first: bool) -> int:
        descriptor = ctypes.c_void_p()
        if not _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(pipe_sddl(), 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), descriptor, False)
            handle = _k32.CreateNamedPipeW(
                name, _PIPE_ACCESS_DUPLEX | (_FIRST_INSTANCE if first else 0), _PIPE_MODE, _UNLIMITED,
                MAX_LINE_BYTES, MAX_LINE_BYTES, 0, ctypes.byref(attributes),
            )  # fmt: skip
            if handle is None or handle == _INVALID:
                raise ctypes.WinError(ctypes.get_last_error())
            return int(handle)
        finally:
            _k32.LocalFree(descriptor)

    def _connect_pipe(handle: int) -> bool:
        if _k32.ConnectNamedPipe(handle, None):
            return True
        return ctypes.get_last_error() == _ERROR_PIPE_CONNECTED

    def _read_line(handle: int) -> bytes:
        data = b""
        buffer = ctypes.create_string_buffer(4096)
        read = wintypes.DWORD()
        while b"\n" not in data and len(data) <= MAX_LINE_BYTES:
            if not _k32.ReadFile(handle, buffer, len(buffer), ctypes.byref(read), None) or read.value == 0:
                break
            data += buffer.raw[: read.value]
        return data.split(b"\n", 1)[0] if b"\n" in data else data

    def _write_all(handle: int, payload: bytes) -> None:
        written = wintypes.DWORD()
        _k32.WriteFile(handle, payload, len(payload), ctypes.byref(written), None)

    def _close_pipe(handle: int, flush: bool = False) -> None:
        if flush:
            _k32.FlushFileBuffers(handle)
        _k32.DisconnectNamedPipe(handle)
        _k32.CloseHandle(handle)

else:  # pragma: no cover - the pipe exists on Windows only

    def pipe_sddl() -> str:
        raise OSError("named pipes exist on Windows only")

    def _create_pipe(name: str, first: bool) -> int:
        raise OSError("named pipes exist on Windows only")

    def _connect_pipe(handle: int) -> bool:
        return False

    def _read_line(handle: int) -> bytes:
        return b""

    def _write_all(handle: int, payload: bytes) -> None:
        return None

    def _close_pipe(handle: int, flush: bool = False) -> None:
        return None


def default_transport(system: bool = False) -> Transport:
    """The pipe on Windows and the Unix socket elsewhere."""
    if sys.platform == "win32":
        return NamedPipeTransport(pipe_name())
    return UnixSocketTransport(socket_path(system), 0o660 if system else 0o600)


async def start_local_api(agent: Any, transport: Optional[Transport] = None) -> Optional[LocalApi]:
    """Start the Local_API for ``agent``. A failure is logged and the worker goes on without it."""
    api = LocalApi(AgentBackend(agent), transport or default_transport())
    try:
        await api.start()
    except OSError as exc:
        logger.warning("the local api could not start (%s)", type(exc).__name__)
        return None
    return api


__all__ = ["DURATION_TOKENS", "LocalApi", "AgentBackend", "start_local_api", "default_transport", "OPERATIONS"]

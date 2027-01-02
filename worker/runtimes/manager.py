import asyncio
import logging

from .base import RuntimeAdapter, RuntimeInfo

logger = logging.getLogger(__name__)


class RuntimeManager:
    """Discovers the supported runtimes that answer on this machine and reports them in ``hello``.

    It reaches a runtime only through the ``RuntimeAdapter`` contract. A runtime whose
    ``discover`` returns ``None`` or raises is reported as absent from ``hello``.
    """

    def __init__(self, adapters: list[RuntimeAdapter]):
        self._adapters: dict[str, RuntimeAdapter] = {a.name: a for a in adapters}
        self._info: dict[str, RuntimeInfo] = {}

    async def discover(self) -> list[RuntimeInfo]:
        """Probe every adapter (at startup and on each heartbeat) and keep those that respond."""
        found: dict[str, RuntimeInfo] = {}
        results = await asyncio.gather(*(self._probe(a) for a in self._adapters.values()))
        for adapter, info in zip(self._adapters.values(), results):
            if info is not None:
                found[adapter.name] = RuntimeInfo(info.name, info.version, adapter.managed, info.backend, info.status, info.builds)
        for name in found.keys() - self._info.keys():
            logger.info("Runtime %s discovered", name)
        self._info = found
        return list(found.values())

    @staticmethod
    async def _probe(adapter: RuntimeAdapter) -> RuntimeInfo | None:
        try:
            return await adapter.discover()
        except Exception as exc:  # unreachable runtime, bad payload
            logger.info("Runtime %s not available (%s)", adapter.name, type(exc).__name__)
            return None

    def adapter(self, name: str) -> RuntimeAdapter | None:
        """Adapter of a discovered runtime."""
        return self._adapters[name] if name in self._info else None

    def active(self) -> list[RuntimeAdapter]:
        return [self._adapters[n] for n in self._info]

    def hello_runtimes(self) -> list[dict[str, object]]:
        """``hello.runtimes``: name, version, kind, backend and status for each discovered runtime."""
        return [info.to_hello() for info in self._info.values()]

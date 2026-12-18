import logging
import os

from .base import LocalRuntime

logger = logging.getLogger(__name__)

RUNTIME_MODES = ("auto", "ollama", "vllm")
DEFAULT_PREFERENCE = ("ollama", "vllm")


class RuntimeRegistry:
    """Detects which Local_Runtimes are reachable and maps model names to them.

    Probing uses ``list_models()`` (the adapters apply a 5 s timeout), so a runtime is
    active when its endpoint answers. Security verdicts are a separate concern.
    """

    def __init__(
        self,
        adapters: dict[str, LocalRuntime],
        mode: str = "auto",
        preference: list[str] | tuple[str, ...] = DEFAULT_PREFERENCE,
        platform_is_windows: bool | None = None,
    ):
        if mode not in RUNTIME_MODES:
            raise ValueError(f"Invalid runtime mode {mode!r}. Accepted values: {', '.join(RUNTIME_MODES)}")
        self.mode = mode
        self._adapters = dict(adapters)
        self._preference = [n for n in preference if n in self._adapters]
        self._preference += [n for n in self._adapters if n not in self._preference]
        self._windows = os.name == "nt" if platform_is_windows is None else platform_is_windows
        self._models: dict[str, list[str]] = {}  # active runtime name -> model names
        self._reported_down: set[str] = set()  # runtimes whose outage was already logged
        self._none_reported = False
        self.refresh()

    def _candidates(self) -> list[str]:
        names = self._preference if self.mode == "auto" else [self.mode]
        return [n for n in names if n in self._adapters]

    def refresh(self) -> None:
        """Re-probe candidates. Called at startup and on every heartbeat."""
        active: dict[str, list[str]] = {}
        failures: dict[str, str] = {}
        for name in self._candidates():
            adapter = self._adapters[name]
            try:
                active[name] = list(adapter.list_models())
            except Exception as exc:  # unreachable, auth failure, bad payload
                reason = getattr(exc, "reason", "") or type(exc).__name__
                failures[name] = f"{name} at {getattr(adapter, 'base_url', '?')} ({reason})"
        previous = set(self._models)
        self._models = active
        for name in active:
            if name not in previous:
                logger.info("Runtime %s answered the probe and was activated (%d models)", name, len(active[name]))
        # Log each outage once. The runtime is logged again only after it answered and went down again.
        self._reported_down &= set(self._candidates()) - set(active)
        if not active:
            if not self._none_reported:
                self._none_reported = True
                logger.warning("No local runtime available; probed: %s. Will retry on next heartbeat.", "; ".join(failures.values()) or "none")
                if self.mode == "vllm" and self._windows:
                    logger.warning("vLLM runs on Windows only through WSL2 or Docker; make sure the endpoint is reachable.")
            self._reported_down.update(failures)
        else:
            self._none_reported = False
            for name, failure in failures.items():
                if name not in self._reported_down:
                    self._reported_down.add(name)
                    logger.info("Runtime not available: %s", failure)

    def active_runtimes(self) -> list[LocalRuntime]:
        return [self._adapters[n] for n in self._preference if n in self._models]

    def models_for(self, runtime_name: str) -> list[str]:
        return list(self._models.get(runtime_name, []))

    def resolve(self, model_name: str) -> LocalRuntime | None:
        """Adapter that serves ``model_name``; preference order breaks ties."""
        for name in self._preference:
            if model_name in self._models.get(name, ()):
                return self._adapters[name]
        return None

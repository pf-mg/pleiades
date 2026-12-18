"""Property: an outage of a runtime is logged once per up-to-down transition, never on every refresh.

**Validates: Requirements 12.1**
"""
import logging

from hypothesis import given, settings, strategies as st

from runtimes.registry import RuntimeRegistry


class _Runtime:
    name = "ollama"
    base_url = "http://127.0.0.1:11434"

    def __init__(self):
        self.up = True

    def list_models(self):
        if not self.up:
            raise ConnectionError("down")
        return ["m"]


class _Collector(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.outages = 0

    def emit(self, record):
        if "No local runtime available" in record.getMessage():
            self.outages += 1


@settings(max_examples=60, deadline=None)
@given(st.lists(st.booleans(), min_size=1, max_size=40))
def test_outage_logged_once_per_transition(states):
    runtime = _Runtime()
    runtime.up = states[0]
    handler = _Collector()
    logger = logging.getLogger("runtimes.registry")
    logger.addHandler(handler)
    try:
        registry = RuntimeRegistry({"ollama": runtime}, mode="ollama")
        for state in states[1:]:
            runtime.up = state
            registry.refresh()
    finally:
        logger.removeHandler(handler)
    transitions = (not states[0]) + sum(1 for a, b in zip(states, states[1:]) if a and not b)
    assert handler.outages == transitions

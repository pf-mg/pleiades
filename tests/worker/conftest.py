import pytest


@pytest.fixture(autouse=True)
def readable_gpu(monkeypatch):
    """The test machine may have no NVIDIA GPU. Without one the agent serves nothing (Requirement 4.3), so tests
    that need a serving agent get a GPU with plenty of free memory. A test that checks the no-GPU case patches it back."""
    from cli import agent

    monkeypatch.setattr(agent, "gpu_memory_gb", lambda: (1.0, 64.0))

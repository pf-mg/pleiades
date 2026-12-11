import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from cli.security import validate_ollama_url
from runtimes.ollama import OllamaRuntime


def test_reject_non_loopback_hosts():
    assert validate_ollama_url("http://0.0.0.0:11434")["host_allowed"] is False
    assert validate_ollama_url("http://192.0.2.10:11434")["host_allowed"] is False
    assert validate_ollama_url("http://127.0.0.1:11434")["host_allowed"] is True


def test_ollama_runtime_uses_trust_env_false():
    source = (ROOT / "worker" / "runtimes" / "ollama.py").read_text()
    assert "trust_env=False" in source

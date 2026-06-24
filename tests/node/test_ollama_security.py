import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.modules.pop("app", None)
sys.path.insert(0, str(ROOT / "pleiades-node"))
from app.ollama_security import validate_ollama_url
from app.runtime.ollama import OllamaRuntime


def test_reject_non_loopback_hosts():
    assert validate_ollama_url("http://0.0.0.0:11434")["host_allowed"] is False
    assert validate_ollama_url("http://192.168.0.10:11434")["host_allowed"] is False
    assert validate_ollama_url("http://127.0.0.1:11434")["host_allowed"] is True


def test_ollama_runtime_uses_trust_env_false():
    source = (ROOT / "pleiades-node" / "app" / "runtime" / "ollama.py").read_text()
    assert "trust_env=False" in source

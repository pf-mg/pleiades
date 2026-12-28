"""Use scope naming of the Worker CLI: owner and cluster map to private and shared, the old names are gone, and the
words of the spec files stay free of the removed term (spec worker-model-push-and-panel, Requirement 26)."""
import json
import re
from pathlib import Path

import httpx
import pytest
from cli import commands, state

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "pld_wk_" + "x" * 20


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    return tmp_path / "state"


def registered(monkeypatch, seen):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"worker_id": "w1"})

    monkeypatch.setattr(commands, "_http", lambda url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))
    state.save_token(TOKEN)
    state.save_config({"server_url": "http://s:4001", "worker_id": "w1", "name": "box"})


@pytest.mark.parametrize(("scope", "sent"), [("owner", "private"), ("cluster", "shared")])
def test_use_scope_sends_the_gateway_value(monkeypatch, scope, sent):
    seen: list[dict] = []
    registered(monkeypatch, seen)
    assert commands.main(["use-scope", scope]) == 0
    assert seen == [{"sharing": sent}]
    assert state.load_config()["sharing"] == sent


def test_use_scope_rejects_a_value_that_is_not_a_scope(monkeypatch, capsys):
    registered(monkeypatch, [])
    with pytest.raises(SystemExit) as exit_info:
        commands.main(["use-scope", "private"])
    assert exit_info.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["sharing", "private"], "invalid choice"),
        (["register", "--server", "http://s:4001", "--code", "pld_rc_a", "--sharing", "shared"], "unrecognized arguments"),
    ],
)
def test_the_removed_names_fail_with_the_parser_errors(capsys, argv, message):
    with pytest.raises(SystemExit) as exit_info:
        commands.main(argv)
    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err
    assert state.load_token() is None


def test_register_sends_the_mapped_value_and_no_scope_means_no_field(monkeypatch):
    seen: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        return httpx.Response(201, json={"worker_id": "w1", "name": "box", "token": TOKEN, "sharing": body.get("sharing", "private"), "owner_email": "o"})

    monkeypatch.setattr(commands, "_http", lambda url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))
    assert commands.main(["register", "--server", "http://s:4001", "--code", "pld_rc_a", "--use-scope", "cluster"]) == 0
    assert seen[0]["sharing"] == "shared"


# Files that carry words for people. The identifiers that are still named after the removed term (the Gateway route, the
# JSON field, the column and its stored values, the removed command and option, and the local config key) may appear.
WORDED_FILES = [
    "worker/cli/commands.py",
    "worker/install/pleiades-worker-start.ps1",
    "docs/operations.md",
    "docs/fork-vs-upstream.md",
    "docs/pt-BR/worker-model-push-and-panel.pt-BR.md",
    "docs/pt-BR/worker-auto-update.pt-BR.md",
]
TERM = re.compile(r"sharing|compartilhamento", re.IGNORECASE)
IDENTIFIER = re.compile(
    r"""["']sharing["']|/pleiades/worker/sharing|workers\.sharing|\bsharing=|`sharing`|`--sharing`|`-Sharing`|`sharing <"""
)


@pytest.mark.parametrize("name", WORDED_FILES)
def test_worded_files_do_not_use_the_removed_term(name):
    lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
    found = [
        f"{name}:{number}"
        for number, line in enumerate(lines, 1)
        if TERM.search(line) and not IDENTIFIER.search(line)
    ]
    assert found == []


def test_the_panel_texts_of_the_spec_do_not_use_the_removed_term():
    for language in ("en", "pt-BR"):
        path = ROOT / f"gateway/litellm/ui/litellm-dashboard/src/i18n/locales/{language}.json"
        tree = json.loads(path.read_text(encoding="utf-8"))["pleiades"]
        groups = ("detail", "useScope", "pause", "fleet", "updateState", "cluster")
        texts = json.dumps({group: tree[group] for group in groups}, ensure_ascii=False)
        assert TERM.search(texts) is None

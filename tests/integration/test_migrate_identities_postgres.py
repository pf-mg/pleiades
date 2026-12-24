"""The Migration_Tool (``scripts/migrate-identities.py``) against a seeded throwaway PostgreSQL at revision 0012.

Covers resolved rows, the Unresolved_Rows of each table, an old e-mail of a user in the Identity_Map, ``--dry-run``
changing nothing and a second run giving the same database (Requirements 4.3 to 4.8 and 4.11).
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "migrate-identities.py"
AT = chr(64)
ANA = "0a0a0a0a-0000-4000-8000-0000000000aa"
BOB = "0b0b0b0b-0000-4000-8000-0000000000bb"
ANA_MAIL = "ana" + AT + "example.test"
ANA_OLD = "ana.old" + AT + "example.test"
BOB_MAIL = "bob" + AT + "example.test"
GONE = "gone" + AT + "example.test"
IDENTITY_MAP = {ANA_MAIL: ANA, ANA_OLD.upper(): ANA, BOB_MAIL: BOB}
TABLES = (
    "usage", "quota_overrides", "jobs", "auto_decisions", "model_requests", "workers", "registration_codes",
    "worker_models", "worker_allocations",
)  # fmt: skip


def _tool():
    spec = importlib.util.spec_from_file_location("migrate_identities", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up while the class is built
    spec.loader.exec_module(module)
    return module


def _snapshot(engine) -> dict:
    with engine.connect() as conn:
        tables = {r[0] for r in conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))}
        out = {"tables": sorted(tables)}
        for t in TABLES + tuple(t for t in ("usage_unresolved", "jobs_unresolved", "auto_decisions_unresolved") if t in tables):
            out[t] = sorted(str(r[0]) for r in conn.execute(text(f'SELECT to_jsonb(x)::text FROM "pleiades"."{t}" x')))
    return out


def _seed(engine) -> None:
    with engine.begin() as conn:
        usage = "INSERT INTO pleiades.usage (email, model, requested_model, input_tokens, output_tokens, weight, weighted_tokens) VALUES (:e, 'm', 'm', 1, 1, 1, 2)"
        for email in (ANA_MAIL, " Ana" + AT + "Example.test ", ANA_OLD, BOB_MAIL, GONE, ""):
            conn.execute(text(usage), {"e": email})
        for i, email in enumerate((ANA_MAIL, GONE)):
            conn.execute(
                text("INSERT INTO pleiades.jobs (id, email, model, state, payload) VALUES (:i, :e, 'm', 'done', '{\"messages\": []}')"),
                {"i": f"j{i}", "e": email},
            )
        for email in (BOB_MAIL, GONE):
            conn.execute(text("INSERT INTO pleiades.auto_decisions (email, tier, model) VALUES (:e, 1, 'm')"), {"e": email})
        # Ana has an override written by the new Gateway (user_id set) and an older one under her old e-mail.
        conn.execute(
            text("INSERT INTO pleiades.quota_overrides (email, user_id, limit_5h, updated_at) VALUES (:e, CAST(:u AS uuid), 10, now())"),
            {"e": ANA, "u": ANA},
        )
        overrides = "INSERT INTO pleiades.quota_overrides (email, limit_5h, limit_week, updated_at) VALUES (:e, :l, 99, now() - interval '1 day')"
        for email, limit in ((ANA_OLD, 20), (BOB_MAIL, 30), (GONE, 40)):
            conn.execute(text(overrides), {"e": email, "l": limit})
        workers = "INSERT INTO pleiades.workers (id, name, state, token_hash, owner_email) VALUES (:i, :n, 'online', :h, :e)"
        for wid, name, email in (("w-ana", "ana-box", ANA_MAIL), ("w-gone", "gone-box", GONE), ("w-farm", "farm", None)):
            conn.execute(text(workers), {"i": wid, "n": name, "h": "h-" + wid, "e": email})
        conn.execute(text("INSERT INTO pleiades.models (model, state, updated_by) VALUES ('m', 'available', 't')"))
        conn.execute(text("INSERT INTO pleiades.worker_models (worker_id, model, runtime) VALUES ('w-gone', 'm', 'ollama'), ('w-ana', 'm', 'ollama')"))
        conn.execute(
            text("INSERT INTO pleiades.worker_allocations (worker_id, model, state, requested_by) VALUES ('w-gone', 'm', 'active', 'admin')")
        )
        conn.execute(
            text("INSERT INTO pleiades.model_requests (model, worker_id, owner_email) VALUES ('m', 'w-ana', :a), ('m', 'w-gone', :g)"),
            {"a": ANA_MAIL, "g": GONE},
        )
        codes = "INSERT INTO pleiades.registration_codes (code_hash, created_by, owner_email, expires_at) VALUES (:h, 'admin', :e, now() + interval '1 day')"
        for code_hash, email in (("c-bob", BOB_MAIL), ("c-gone", GONE), ("c-farm", None)):
            conn.execute(text(codes), {"h": code_hash, "e": email})


def _run(tool, url, dry_run=False):
    out = io.StringIO()
    reports = tool.run(url, tool.normalize_identity_map(IDENTITY_MAP), dry_run, out)
    return {r.table: r for r in reports}, out.getvalue()


@pytest.fixture()
def seeded(database_url):
    upgrade(database_url, "0012")
    engine = create_engine(sqlalchemy_url(database_url))
    _seed(engine)
    yield engine, database_url
    engine.dispose()


def test_dry_run_reports_and_changes_nothing(seeded):
    engine, url = seeded
    before = _snapshot(engine)
    reports, out = _run(_tool(), url, dry_run=True)
    assert _snapshot(engine) == before
    assert "usage_unresolved" not in before["tables"]
    assert (reports["usage"].resolved, reports["usage"].unresolved) == (4, {"": 1, GONE: 1})
    assert reports["quota_overrides"].resolved == 1 and list(reports["quota_overrides"].unresolved) == [GONE]
    assert (reports["workers"].resolved, list(reports["workers"].unresolved)) == (1, [GONE])
    assert out.startswith("DRY RUN") and f"unresolved e-mail: {GONE} (1 rows)" in out
    assert "worker revoked, the owner registers it again: gone-box" in out


def test_a_run_resolves_moves_deletes_revokes_and_a_second_run_changes_nothing(seeded):
    engine, url = seeded
    tool = _tool()
    reports, out = _run(tool, url)
    with engine.connect() as conn:
        def q(sql):
            return conn.execute(text(sql)).all()

        # Resolved: every e-mail of Ana (case, spaces, old e-mail) gets her User_Id.
        assert sorted((r[0], r[1]) for r in q("SELECT user_id::text, count(*) FROM pleiades.usage GROUP BY 1")) == [(ANA, 3), (BOB, 1)]
        assert {r[0] for r in q("SELECT email FROM pleiades.usage_unresolved")} == {"", GONE}
        assert q("SELECT id, payload FROM pleiades.jobs_unresolved") == [("j1", None)]
        assert q("SELECT id, user_id::text FROM pleiades.jobs") == [("j0", ANA)]
        assert q("SELECT email FROM pleiades.auto_decisions_unresolved") == [(GONE,)]
        assert q("SELECT user_id::text FROM pleiades.auto_decisions") == [(BOB,)]
        # One override per User_Id: Ana keeps the row the new Gateway wrote, her older one is deleted.
        assert sorted(q("SELECT user_id::text, limit_5h FROM pleiades.quota_overrides")) == sorted([(ANA, 10), (BOB, 30)])
        assert q("SELECT worker_id, user_id::text FROM pleiades.model_requests") == [("w-ana", ANA)]
        workers = {r[0]: r[1:] for r in q("SELECT id, state, token_hash, owner_user_id::text, owner_email FROM pleiades.workers")}
        assert workers["w-ana"] == ("online", "h-w-ana", ANA, ANA_MAIL)
        assert workers["w-gone"] == ("revoked", None, None, None)
        assert workers["w-farm"] == ("online", "h-w-farm", None, None)
        assert q("SELECT worker_id FROM pleiades.worker_models") == [("w-ana",)]
        assert q("SELECT count(*) FROM pleiades.worker_allocations") == [(0,)]
        codes = {r[0]: r[1:] for r in q("SELECT code_hash, owner_user_id::text, expires_at <= now() FROM pleiades.registration_codes")}
        assert codes == {"c-bob": (BOB, False), "c-gone": (None, True), "c-farm": (None, False)}
    assert "unresolved override, deleted: " + GONE + " (limit_5h=40, limit_week=99, limit_month=-)" in out
    assert "duplicate override of the same user, deleted: " + ANA_OLD in out
    assert "registration code expired" in out and "owner " + GONE in out

    after = _snapshot(engine)
    again, out2 = _run(tool, url)
    assert _snapshot(engine) == after
    assert all(r.resolved == 0 and not r.unresolved for r in again.values()), out2


def test_the_cli_refuses_a_bad_map_and_a_schema_after_0013(seeded, tmp_path, capsys):
    engine, url = seeded
    tool = _tool()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({ANA_MAIL: "not-a-uuid"}), encoding="utf-8")
    assert tool.main(["--identity-map", str(bad), "--database-url", url]) == tool.EXIT_CONFIG
    assert "not a canonical UUID" in capsys.readouterr().err
    good = tmp_path / "map.json"
    good.write_text(json.dumps(IDENTITY_MAP), encoding="utf-8")
    assert tool.main(["--identity-map", str(good), "--database-url", url], out=io.StringIO()) == tool.EXIT_OK
    upgrade(url, "0013")
    assert tool.main(["--identity-map", str(good), "--database-url", url, "--dry-run"]) == tool.EXIT_CONFIG
    assert "before 0013" in capsys.readouterr().err

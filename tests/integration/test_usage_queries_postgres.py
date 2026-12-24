"""Aggregate usage queries of the Quotas page against a real PostgreSQL, on a seeded multi-user, multi-day set.

Each reader call must run exactly one SQL statement, and the totals, the local-day grouping, the partial rows and
the export must match the figures worked out by hand below.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, event, text  # noqa: E402

from server.admin.reader import PostgresPanelReader  # noqa: E402
from server.admin.usage_query import UsageFilter, build_export_rows  # noqa: E402
from server.database import sqlalchemy_url, upgrade  # noqa: E402

ZONE = ZoneInfo("America/Sao_Paulo")  # UTC-3 all year in 2030
NOW = datetime(2030, 6, 12, 15, 30, tzinfo=timezone.utc)  # Wednesday 12:30 local
ANA = "000000a1-0000-4000-8000-0000000000a1"
BOB = "000000b2-0000-4000-8000-0000000000b2"
CARL = "000000c3-0000-4000-8000-0000000000c3"  # usage only: no identity record

# (user, at, model, input, output, weighted, partial)
USAGE = [
    (ANA, "2030-06-12T15:00:00Z", "m1", 10, 20, 30, False),  # local day 12, inside the 5 h window
    (ANA, "2030-06-12T02:30:00Z", "m1", 1, 1, 2, True),  # 23:30 local on the 11th: a UTC grouping would say the 12th
    (ANA, "2030-06-10T12:00:00Z", "m2", 5, 5, 20, False),  # Monday of this week
    (BOB, "2030-06-12T12:00:00Z", "m1", 2, 3, 7, False),
    (BOB, "2030-05-20T12:00:00Z", "m2", 50, 50, 100, False),  # in the 30 day range, before the month window
    (CARL, "2030-06-11T18:00:00Z", "m1", 4, 4, 8, False),
]


@pytest.fixture()
def seeded(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."identities" (user_id, email, name) VALUES '
                "(CAST(:a AS uuid), 'ana@example', 'Ana Souza'), (CAST(:b AS uuid), 'bob@example', NULL)"
            ),
            {"a": ANA, "b": BOB},
        )
        conn.execute(
            text('INSERT INTO "pleiades"."quota_overrides" (user_id, limit_5h, updated_by) VALUES (CAST(:b AS uuid), 10, \'admin\')'),
            {"b": BOB},
        )
        for user, at, model, tin, tout, weighted, partial in USAGE:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, input_tokens, output_tokens, '
                    "weight, weighted_tokens, at, partial) VALUES (CAST(:u AS uuid), 'x', :m, :m, :i, :o, 1, :w, :at, :p)"
                ),
                {"u": user, "m": model, "i": tin, "o": tout, "w": weighted, "at": datetime.fromisoformat(at.replace("Z", "+00:00")), "p": partial},
            )
    reader = PostgresPanelReader(database_url, ZONE)
    statements: list[str] = []

    @event.listens_for(reader._engine, "before_cursor_execute")
    def count(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    yield reader, statements
    reader.dispose()
    engine.dispose()


def run(coro):
    return asyncio.run(coro)


def test_list_returns_window_totals_for_every_user_in_one_query(seeded):
    reader, statements = seeded
    rows, total = run(reader.identities_page(UsageFilter(sort="used_week", order="desc"), NOW))
    assert len(statements) == 1
    assert total == 3
    assert [r["user_id"] for r in rows] == [ANA, CARL, BOB]
    by_id = {r["user_id"]: r for r in rows}
    assert by_id[ANA]["used"] == {"5h": 30.0, "week": 52.0, "month": 52.0}
    assert by_id[BOB]["used"] == {"5h": 7.0, "week": 7.0, "month": 7.0}  # the May row is outside every window
    assert by_id[CARL]["used"] == {"5h": 0.0, "week": 8.0, "month": 8.0}
    assert (by_id[ANA]["email"], by_id[ANA]["name"]) == ("ana@example", "Ana Souza")
    assert (by_id[CARL]["email"], by_id[CARL]["name"]) == (None, None)  # unknown user: usage only
    assert by_id[BOB]["override"] == {"5h": 10.0, "week": None, "month": None}
    assert by_id[ANA]["override"] is None


def test_list_search_sort_and_pages(seeded):
    reader, _ = seeded
    rows, total = run(reader.identities_page(UsageFilter(search="SOUZA"), NOW))
    assert (total, [r["user_id"] for r in rows]) == (1, [ANA])
    rows, total = run(reader.identities_page(UsageFilter(search="000000b2"), NOW))
    assert [r["user_id"] for r in rows] == [BOB]
    rows, total = run(reader.identities_page(UsageFilter(search="%"), NOW))
    assert (total, rows) == (0, [])  # a wildcard is plain text
    rows, total = run(reader.identities_page(UsageFilter(page=2, page_size=2), NOW))
    assert total == 3 and [r["user_id"] for r in rows] == [CARL]  # e-mail order, the user without a label last
    rows, total = run(reader.identities_page(UsageFilter(page=9), NOW))
    assert (total, rows) == (3, [])


def test_series_groups_by_local_day_with_zero_days_and_partial_rows(seeded):
    reader, statements = seeded
    series = run(reader.usage_series(UsageFilter(days=7), NOW))
    assert len(statements) == 1
    assert [d["day"] for d in series] == [f"2030-06-{day:02d}" for day in range(6, 13)]
    by_day = {d["day"]: d for d in series}
    assert by_day["2030-06-12"] == {"day": "2030-06-12", "requests": 2, "input_tokens": 12, "output_tokens": 23, "weighted_tokens": 37.0, "active_users": 2}
    assert by_day["2030-06-11"]["requests"] == 2 and by_day["2030-06-11"]["weighted_tokens"] == 10.0  # includes the partial row
    assert by_day["2030-06-10"]["weighted_tokens"] == 20.0
    assert by_day["2030-06-08"] == {"day": "2030-06-08", "requests": 0, "input_tokens": 0, "output_tokens": 0, "weighted_tokens": 0.0, "active_users": 0}
    assert len(run(reader.usage_series(UsageFilter(days=30), NOW))) == 30
    only_bob = run(reader.usage_series(UsageFilter(days=30, user_id=BOB), NOW))
    assert sum(d["weighted_tokens"] for d in only_bob) == 107.0


def test_summary_by_model_and_top_in_one_query_each(seeded):
    reader, statements = seeded
    summary = run(reader.usage_summary(UsageFilter(days=7), NOW))
    assert summary == {"requests": 5, "input_tokens": 22, "output_tokens": 33, "real_tokens": 55, "weighted_tokens": 67.0, "active_users": 3}
    assert run(reader.usage_summary(UsageFilter(days=30), NOW))["requests"] == 6
    assert len(statements) == 2
    statements.clear()
    models = run(reader.usage_by_model(UsageFilter(days=7), NOW))
    assert [(m["model"], m["requests"], m["weighted_tokens"]) for m in models] == [("m1", 4, 47.0), ("m2", 1, 20.0)]
    top = run(reader.usage_top(UsageFilter(days=7), 10, NOW))
    assert [(t["user_id"], t["email"], t["weighted_tokens"]) for t in top] == [(ANA, "ana@example", 52.0), (CARL, None, 8.0), (BOB, "bob@example", 7.0)]
    assert len(run(reader.usage_top(UsageFilter(days=7), 2, NOW))) == 2
    assert len(statements) == 3


def test_export_has_one_row_per_user_day_and_model_in_list_order(seeded):
    reader, statements = seeded
    rows = run(reader.usage_export(UsageFilter(days=7), NOW))
    assert len(statements) == 1
    assert [(r["user_id"], r["day"].isoformat(), r["model"], int(r["requests"])) for r in rows] == [
        (ANA, "2030-06-10", "m2", 1),
        (ANA, "2030-06-11", "m1", 1),
        (ANA, "2030-06-12", "m1", 1),
        (BOB, "2030-06-12", "m1", 1),
        (CARL, "2030-06-11", "m1", 1),
    ]
    lines = build_export_rows(rows)
    assert lines[0] == "user_id,email,day,model,requests,input_tokens,output_tokens,weighted_tokens\r\n"
    assert lines[1] == f"{ANA},ana@example,2030-06-10,m2,1,5,5,20\r\n"
    assert lines[5] == f"{CARL},,2030-06-11,m1,1,4,4,8\r\n"
    searched = run(reader.usage_export(UsageFilter(days=30, search="bob"), NOW))
    assert {r["user_id"] for r in searched} == {BOB} and len(searched) == 2


def test_range_queries_use_the_usage_indexes(seeded, database_url):
    reader, _ = seeded
    engine = create_engine(sqlalchemy_url(database_url))
    try:
        with engine.begin() as conn:
            conn.execute(text('INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, input_tokens, output_tokens, weight, weighted_tokens, at) '
                              "SELECT CAST(:u AS uuid), 'x', 'm1', 'm1', 1, 1, 1, 1, TIMESTAMPTZ '2029-01-01' + g * interval '1 minute' FROM generate_series(1, 20000) g"), {"u": ANA})
            conn.execute(text('ANALYZE "pleiades"."usage"'))
            from server.admin.usage_query import build_series_query  # noqa: PLC0415

            query = build_series_query(UsageFilter(days=7), NOW, ZONE)
            plan = "\n".join(r[0] for r in conn.execute(text("EXPLAIN " + query.sql), query.params))
        assert "Seq Scan" not in plan, plan
    finally:
        engine.dispose()

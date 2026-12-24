"""Property 21: the admin user list is filtered, sorted and paginated consistently with the export.

*For any* set of identities, usage rows and (search, sort, order, page, page_size), the page returned by the list query
holds exactly the matching users, ordered by the requested field and direction, sliced to the page. The pages put
together are the full ordered list, and the export of the same filter holds the usage of those users in that same order.

Runs against a real PostgreSQL (``PLEIADES_TEST_POSTGRES_URL``).

**Validates: Requirements 13.5, 13.6**
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

pytest.importorskip("sqlalchemy")
from sqlalchemy import text  # noqa: E402

from server.admin.reader import PostgresPanelReader  # noqa: E402
from server.admin.usage_query import UsageFilter, range_start  # noqa: E402
from server.quotas.ledger import window_starts  # noqa: E402

ZONE = ZoneInfo("America/Sao_Paulo")
NOW = datetime(2030, 6, 12, 15, 30, tzinfo=timezone.utc)
USER_IDS = [f"{n:08x}-0000-4000-8000-0000000000{n:02x}" for n in (0xA1, 0xB2, 0xC3, 0xD4, 0xE5, 0xF6)]
MODELS = ["m1", "m2", "m3"]
WORDS = st.text(alphabet="abcxyz019", min_size=1, max_size=5)


@st.composite
def _scenario(draw):
    identities = {}
    for uid in USER_IDS:
        if draw(st.booleans()):
            name = draw(st.one_of(st.none(), st.text(alphabet="abcxyzABCXYZ", min_size=1, max_size=5)))
            seen = draw(st.integers(min_value=0, max_value=40 * 24 * 60))
            identities[uid] = {"email": draw(WORDS) + "@x.test", "name": name, "seen": seen}
    usage = []
    for _ in range(draw(st.integers(min_value=0, max_value=18))):
        usage.append(
            {
                "user_id": draw(st.sampled_from(USER_IDS)),
                "age": draw(st.integers(min_value=0, max_value=40 * 24 * 60)),
                "model": draw(st.sampled_from(MODELS)),
                "weighted": draw(st.integers(min_value=0, max_value=1000)),
            }
        )
    pool = [v for i in identities.values() for v in (i["email"], i["name"] or "")] + [u[:6] for u in USER_IDS]
    search = draw(
        st.one_of(
            st.just(""),
            st.sampled_from(pool + ["x.test", "@"]).map(lambda s: s[: max(1, len(s) // 2)] if s else "a"),
            st.text(alphabet="abcxyzABCXYZ019%_\\", max_size=3),
        )
    )
    return {
        "identities": identities,
        "usage": usage,
        "filter": {
            "search": search,
            "sort": draw(st.sampled_from(["name", "email", "last_seen", "used_5h", "used_week", "used_month"])),
            "order": draw(st.sampled_from(["asc", "desc"])),
            "page_size": draw(st.integers(min_value=1, max_value=4)),
            "page": draw(st.integers(min_value=1, max_value=4)),
            "days": draw(st.sampled_from([1, 7, 30, 90])),
        },
    }


def _reference(scenario, widen_days=None):
    """The matching users in order, written straight from the requirement and not from the SQL.

    ``widen_days`` is the export range: it also lists the users with usage anywhere in it.
    """
    ids = defaultdict(lambda: {"email": None, "name": None, "seen": None, "5h": 0, "week": 0, "month": 0})
    for uid, i in scenario["identities"].items():
        ids[uid].update(email=i["email"], name=i["name"], seen=NOW - timedelta(minutes=i["seen"]))
    starts = window_starts(NOW, ZONE)
    floor = min(starts.values())
    if widen_days is not None:
        floor = min(floor, range_start(NOW, ZONE, widen_days))
    for row in scenario["usage"]:
        at = NOW - timedelta(minutes=row["age"])
        if at < floor:
            continue  # a user known only by usage older than every window is not listed
        user = ids[row["user_id"]]
        for window in ("5h", "week", "month"):
            if at >= starts[window]:
                user[window] += row["weighted"]
    needle = scenario["filter"]["search"].strip().lower()
    users = {
        uid: u
        for uid, u in ids.items()
        if needle in (u["email"] or "").lower() or needle in (u["name"] or "").lower() or needle in uid.lower()
    }
    sort, desc = scenario["filter"]["sort"], scenario["filter"]["order"] == "desc"

    def key(uid):
        u = users[uid]
        if sort == "name":
            value = (u["name"] or u["email"] or "").lower() if (u["name"] or u["email"]) else None
        elif sort == "email":
            value = u["email"].lower() if u["email"] else None
        elif sort == "last_seen":
            value = u["seen"]
        else:
            value = u[sort.removeprefix("used_")]
        return value

    ordered = sorted(users)  # tie-break: user_id ascending, whatever the direction
    present = sorted((uid for uid in ordered if key(uid) is not None), key=key, reverse=desc)  # stable: ties keep user_id order
    absent = [uid for uid in ordered if key(uid) is None]  # null sort keys come last in both directions
    return present + absent


@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_scenario())
def test_list_and_export_agree_on_filter_order_and_pages(pg_database, scenario):
    engine, url = pg_database
    with engine.begin() as conn:
        conn.execute(text('TRUNCATE "pleiades"."usage", "pleiades"."identities", "pleiades"."quota_overrides"'))
        for uid, i in scenario["identities"].items():
            seen = NOW - timedelta(minutes=i["seen"])
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."identities" (user_id, email, name, last_seen_at) '
                    "VALUES (CAST(:u AS uuid), :e, :n, :s)"
                ),
                {"u": uid, "e": i["email"], "n": i["name"], "s": seen},
            )
        for row in scenario["usage"]:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, input_tokens, output_tokens, '
                    "weight, weighted_tokens, at) VALUES (CAST(:u AS uuid), 'x', :m, :m, 1, 2, 1, :w, :at)"
                ),
                {"u": row["user_id"], "m": row["model"], "w": row["weighted"], "at": NOW - timedelta(minutes=row["age"])},
            )

    expected = _reference(scenario)
    f = scenario["filter"]
    reader = PostgresPanelReader(url, ZONE)

    async def run():
        page, total = await reader.identities_page(UsageFilter(**f), NOW)
        collected, n = [], 1
        while True:
            rows, _ = await reader.identities_page(UsageFilter(**{**f, "page": n}), NOW)
            if not rows:
                break
            collected += [r["user_id"] for r in rows]
            n += 1
        export = await reader.usage_export(UsageFilter(**f), NOW)
        return page, total, collected, export

    try:
        page, total, collected, export = asyncio.run(run())
    finally:
        reader.dispose()

    start = (f["page"] - 1) * f["page_size"]
    assert total == len(expected)
    assert [r["user_id"] for r in page] == expected[start : start + f["page_size"]]
    assert collected == expected

    # The export holds the usage of the same users, in the same order, and nothing else.
    since = range_start(NOW, ZONE, f["days"])
    in_range = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for row in scenario["usage"]:
        at = NOW - timedelta(minutes=row["age"])
        if since <= at <= NOW:
            cell = in_range[row["user_id"]][(at.astimezone(ZONE).date().isoformat(), row["model"])]
            cell[0] += 1
            cell[1] += row["weighted"]
    export_universe = _reference(scenario, f["days"])
    expected_export_users = [uid for uid in export_universe if uid in in_range]
    # Every user of the list that has usage in the range is in the export, in the same relative order.
    assert [u for u in expected_export_users if u in expected] == [u for u in expected if u in in_range]
    seen_users = []
    for r in export:
        if not seen_users or seen_users[-1] != r["user_id"]:
            seen_users.append(r["user_id"])
    assert seen_users == expected_export_users
    got = {(r["user_id"], r["day"].isoformat(), r["model"]): (int(r["requests"]), int(r["weighted_tokens"])) for r in export}
    want = {(uid, day, model): tuple(v) for uid, cells in in_range.items() if uid in export_universe for (day, model), v in cells.items()}
    assert got == want
    assert len(export) == len(got)

#!/usr/bin/env python3
"""Auto evaluation report: does the Auto classifier beat a fixed-tier baseline?

Reads the recorded Auto choices (``auto_decisions``) and the usage of the routed models (``usage``) from the Gateway
database and prints:

* the distribution of the chosen tiers and the share of downgraded decisions;
* a what-if table: the Weighted_Tokens, and the queue pressure factor, if every request had gone to one fixed tier.
  The cost of a request at tier T is the mean Weighted_Tokens of the decisions that used tier T, so a what-if figure
  equals the actual figure when every decision already used that tier. The queue pressure factor is the what-if
  Weighted_Tokens divided by the Weighted_Tokens the tier carries today (1.0 means no change; empty when the tier
  carries nothing today or has no cost sample);
* with ``--labels file.jsonl`` (one object per line: ``{"text": ..., "tier": 1..4}``, written by the administrator and
  never read from the database): the agreement of the keyword classifier and of each fixed-tier baseline with the labels.

The report holds only counts, shares and token sums. It never has request content, e-mail addresses or label text.
Exit codes: ``0`` done, ``2`` configuration error (database URL, labels file).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, TextIO

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EXIT_OK = 0
EXIT_CONFIG = 2
SCHEMA = "pleiades"
TIERS = (1, 2, 3, 4)
DEFAULT_DAYS = 30


class ConfigError(Exception):
    """The database or the labels file is not usable."""


@dataclass(frozen=True)
class DecisionGroup:
    """``count`` decisions with the same tier and downgraded flag; ``weighted_tokens`` is the total for the group."""

    tier: int
    downgraded: bool
    count: int
    weighted_tokens: float = 0.0
    sampled: bool = True  # False when no usage was found to put a cost on the group


def _share(part: float, whole: float) -> float:
    return part / whole if whole else 0.0


def build_report(groups: Iterable[DecisionGroup]) -> dict[str, Any]:
    """Tier distribution, downgrade share and fixed-tier what-if from grouped decisions."""
    groups = [g for g in groups if g.count > 0 and g.tier in TIERS]
    total = sum(g.count for g in groups)
    downgraded = sum(g.count for g in groups if g.downgraded)
    counts = {t: sum(g.count for g in groups if g.tier == t) for t in TIERS}
    sampled = {t: [g for g in groups if g.tier == t and g.sampled] for t in TIERS}
    tokens = {t: sum(g.weighted_tokens for g in sampled[t]) for t in TIERS}
    sample_count = {t: sum(g.count for g in sampled[t]) for t in TIERS}
    actual_tokens = sum(tokens.values())
    # decisions whose cost is unknown are left out of the actual figure, and count at the mean cost in the what-if
    costed = sum(sample_count.values())
    rows = []
    for t in TIERS:
        unit = tokens[t] / sample_count[t] if sample_count[t] else None
        what_if = unit * costed if unit is not None else None
        rows.append(
            {
                "tier": t,
                "decisions": counts[t],
                "share": _share(counts[t], total),
                "actual_weighted_tokens": tokens[t],
                "what_if_weighted_tokens": what_if,
                "queue_pressure_factor": (what_if / tokens[t]) if what_if is not None and tokens[t] else None,
            }
        )
    return {
        "decisions": total,
        "downgraded": downgraded,
        "downgraded_share": _share(downgraded, total),
        "actual_weighted_tokens": actual_tokens,
        "tiers": rows,
    }


def agreement(labels: Sequence[tuple[str, int]], classify: Callable[[str], int]) -> dict[str, Any]:
    """Share of labels the classifier and each fixed tier get right. The label text is not kept in the result."""
    n = len(labels)
    classifier_hits = sum(1 for text, tier in labels if classify(text) == tier)
    return {
        "labels": n,
        "classifier": _share(classifier_hits, n),
        "baselines": {t: _share(sum(1 for _, tier in labels if tier == t), n) for t in TIERS},
    }


def load_labels(path: str) -> list[tuple[str, int]]:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ConfigError(f"the labels file cannot be read ({type(exc).__name__})") from None
    labels: list[tuple[str, int]] = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            text, tier = item["text"], item["tier"]
        except (ValueError, KeyError, TypeError):
            raise ConfigError(f"labels line {number} is not an object with text and tier") from None
        if not isinstance(text, str) or isinstance(tier, bool) or tier not in TIERS:
            raise ConfigError(f"labels line {number} needs a text and a tier from 1 to 4")
        labels.append((text, int(tier)))
    if not labels:
        raise ConfigError("the labels file has no labels")
    return labels


def fetch_groups(database_url: str, days: int) -> list[DecisionGroup]:
    from sqlalchemy import create_engine, text

    from server.database import sqlalchemy_url

    engine = create_engine(sqlalchemy_url(database_url))
    try:
        with engine.connect() as conn:
            decisions = conn.execute(
                text(
                    f'SELECT tier, model, downgraded, count(*) AS n FROM "{SCHEMA}"."auto_decisions" '
                    "WHERE at >= now() - make_interval(days => :days) GROUP BY tier, model, downgraded"
                ),
                {"days": days},
            ).all()
            usage = conn.execute(
                text(
                    f'SELECT model, avg(weighted_tokens) AS unit FROM "{SCHEMA}"."usage" '
                    "WHERE requested_model = 'auto' AND at >= now() - make_interval(days => :days) GROUP BY model"
                ),
                {"days": days},
            ).all()
    finally:
        engine.dispose()
    unit = {r[0]: float(r[1]) for r in usage}
    merged: dict[tuple[int, bool], list[float]] = {}
    for tier, model, down, n in decisions:
        acc = merged.setdefault((int(tier), bool(down)), [0, 0.0, 0])  # count, tokens, costed count
        acc[0] += int(n)
        if model in unit:
            acc[1] += unit[model] * int(n)
            acc[2] += int(n)
    groups: list[DecisionGroup] = []
    for (tier, down), (n, tok, costed) in merged.items():
        if costed == n:
            groups.append(DecisionGroup(tier, down, n, tok))
        else:  # part of the group has no usage: cost only the part that has
            if costed:
                groups.append(DecisionGroup(tier, down, costed, tok))
            groups.append(DecisionGroup(tier, down, n - costed, 0.0, sampled=False))
    return groups


def format_report(report: Mapping[str, Any], agree: Optional[Mapping[str, Any]], days: int) -> str:
    def num(v: Optional[float], spec: str) -> str:
        return "-" if v is None else format(v, spec)

    out = [
        f"Auto evaluation report (last {days} days)",
        f"decisions: {report['decisions']}   downgraded: {report['downgraded']} ({report['downgraded_share']:.1%})",
        "",
        "tier  decisions  share   actual_wt   what_if_wt  pressure_x",
    ]
    for r in report["tiers"]:
        out.append(
            f"{r['tier']:<5} {r['decisions']:<10} {r['share']:<7.1%} {r['actual_weighted_tokens']:<11.0f} "
            f"{num(r['what_if_weighted_tokens'], '<11.0f')} {num(r['queue_pressure_factor'], '.2f')}"
        )
    if agree is not None:
        out += ["", f"agreement with {agree['labels']} labels", f"  keyword classifier: {agree['classifier']:.1%}"]
        out += [f"  fixed tier {t}: {v:.1%}" for t, v in agree["baselines"].items()]
    return "\n".join(out)


def _keyword_tier(text: str) -> int:
    from server.provider.auto import score_text

    return score_text(text)[0]


def main(argv: Optional[list[str]] = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description="Report on the Auto choices against fixed-tier baselines.")
    parser.add_argument("--database-url", default=None, help="PostgreSQL URL (default: the DATABASE_URL variable)")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS, help="days of history to read (default 30)")
    parser.add_argument("--labels", default=None, help="JSONL file of {text, tier} written by the administrator")
    parser.add_argument("--json", action="store_true", help="print the figures as JSON")
    args = parser.parse_args(argv)
    try:
        if args.days < 1:
            raise ConfigError("--days must be at least 1")
        url = args.database_url or os.environ.get("DATABASE_URL")
        if not url:
            raise ConfigError("DATABASE_URL is not set and --database-url was not given")
        labels = load_labels(args.labels) if args.labels else None
        try:
            groups = fetch_groups(url, args.days)
        except Exception as exc:  # no URL or password in the message
            raise ConfigError(f"the database step failed ({type(exc).__name__})") from None
        report = build_report(groups)
        agree = agreement(labels, _keyword_tier) if labels is not None else None
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    if args.json:
        print(json.dumps({"report": report, "agreement": agree}, indent=2), file=out)
    else:
        print(format_report(report, agree, args.days), file=out)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

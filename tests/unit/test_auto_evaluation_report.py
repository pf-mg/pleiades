"""Auto evaluation report (scripts/auto-evaluation-report.py): pure figures and the labels file."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("auto_evaluation_report", ROOT / "scripts" / "auto-evaluation-report.py")
rep = importlib.util.module_from_spec(_SPEC)
sys.modules["auto_evaluation_report"] = rep
_SPEC.loader.exec_module(rep)  # type: ignore[union-attr]

G = rep.DecisionGroup


def test_distribution_and_downgrade_share():
    r = rep.build_report([G(1, False, 6, 60.0), G(2, True, 2, 40.0), G(2, False, 2, 40.0)])
    assert r["decisions"] == 10
    assert sum(t["decisions"] for t in r["tiers"]) == 10
    assert r["downgraded_share"] == pytest.approx(0.2)


def test_what_if_equals_actual_when_all_use_that_tier():
    r = rep.build_report([G(3, False, 4, 80.0), G(3, True, 1, 20.0)])
    row = next(t for t in r["tiers"] if t["tier"] == 3)
    assert row["what_if_weighted_tokens"] == pytest.approx(row["actual_weighted_tokens"])
    assert row["queue_pressure_factor"] == pytest.approx(1.0)
    assert next(t for t in r["tiers"] if t["tier"] == 1)["what_if_weighted_tokens"] is None


def test_empty_report():
    r = rep.build_report([])
    assert r["decisions"] == 0 and r["downgraded_share"] == 0.0


def test_agreement_and_no_text_in_result(tmp_path):
    f = tmp_path / "labels.jsonl"
    f.write_text('{"text": "secret words", "tier": 1}\n{"text": "other", "tier": 2}\n', encoding="utf-8")
    labels = rep.load_labels(str(f))
    a = rep.agreement(labels, lambda text: 1)
    assert a["classifier"] == 0.5 and a["baselines"][2] == 0.5
    assert "secret" not in json.dumps(a)


def test_bad_labels_rejected(tmp_path):
    f = tmp_path / "bad.jsonl"
    f.write_text('{"text": "x", "tier": 9}\n', encoding="utf-8")
    with pytest.raises(rep.ConfigError):
        rep.load_labels(str(f))


def test_main_without_database_url_is_config_error(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert rep.main([]) == rep.EXIT_CONFIG

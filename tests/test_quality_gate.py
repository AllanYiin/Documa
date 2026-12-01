"""Stable quality fails closed when a scored case or citation regresses."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import runpy

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/quality_gate.py"
GATE = runpy.run_path(str(SCRIPT))


@pytest.fixture
def report():
    policy = {
        "providers": {"pdf": "pymupdf", "keywords": "ngram"},
        "stable_layout": {"two-column": {"metrics": {"reading_order.score": {"floor": 0.85, "baseline": 1.0}}}},
        "observational_layout": {"unstable": "Provider-specific layout case"},
        "stable_retrieval": {"proof": {"metrics": {"citation_roundtrip": {"floor": 1.0, "baseline": 1.0}}}},
    }
    layout = {
        "mode": "quality", "pdf_provider": "pymupdf", "keyword_provider": "ngram",
        "cases": [{
            "case_id": "two-column", "status": "passed",
            "checks": [{"name": "quality_scores", "details": {"reading_order": {"score": 1.0}}}],
        }, {"case_id": "unstable", "status": "failed", "checks": []}],
    }
    evidence = [{"case_id": "proof", "metrics": {"citation_roundtrip": 1.0}}]
    return policy, layout, evidence


def test_observation_failure_does_not_hide_a_stable_regression(report):
    policy, layout, evidence = report
    assert GATE["evaluate"](policy, layout, evidence)["status"] == "PASS"
    bad_order = deepcopy(layout)
    bad_order["cases"][0]["checks"][0]["details"]["reading_order"]["score"] = 0.875
    rejected = GATE["evaluate"](policy, bad_order, evidence)
    assert rejected["status"] == "FAIL"
    assert rejected["failures"][0]["metric"] == "reading_order.score"
    assert rejected["observations"][0]["status"] == "failed"


@pytest.mark.parametrize("bad", [{}, {"citation_roundtrip": False}, {"citation_roundtrip": float("nan")}])
def test_missing_or_invalid_stable_metric_fails(report, bad):
    policy, layout, evidence = report
    evidence[0]["metrics"] = bad
    result = GATE["evaluate"](policy, layout, evidence)
    assert result["status"] == "FAIL"
    assert result["failures"][0]["case_id"] == "proof"


def test_missing_evidence_case_is_an_invalid_report(report):
    policy, layout, _ = report
    with pytest.raises(ValueError, match="cover every stable"):
        GATE["evaluate"](policy, layout, [])


class FixtureCounter:
    name = "fixture-counter"

    def count(self, text):
        return len(text.encode("utf-8")) // 5


def test_incorrect_citation_geometry_is_measured_as_failure(monkeypatch):
    pytest.importorskip("pymupdf")
    policy = json.loads((ROOT / "fixtures/quality/gate-policy.json").read_text(encoding="utf-8"))
    measure = GATE["_score_retrieval"]
    cite = measure.__globals__["cite_block_tool"]
    counter = FixtureCounter()
    monkeypatch.setattr("documa.core.token_counting.get_token_counter", lambda: counter)

    def wrong_page(*args, **kwargs):
        result = cite(*args, **kwargs)
        if receipt := result.get("evidence_receipt"):
            receipt["locator"]["page"] = 999
        return result

    monkeypatch.setitem(measure.__globals__, "cite_block_tool", wrong_page)
    result = measure("pdf-traditional-chinese", policy["stable_retrieval"]["pdf-traditional-chinese"], policy, counter)
    assert result["metrics"]["recall_at_5"] == 1.0
    assert result["metrics"]["citation_roundtrip"] == 0.0
    assert result["metrics"]["stale_detection"] == 1.0

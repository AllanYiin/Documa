"""Measure and enforce the fixed Documa layout and evidence quality baseline."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from typing import Any

from documa.core.token_counting import TiktokenCounter, set_token_counter
from documa.interfaces.tools import cite_block_tool, list_blocks_tool, process_document_tool, read_block_tool, search_blocks_tool
from documa.quality.benchmark import BenchmarkOptions, _ordered_block_texts, run_fixture_benchmark
from documa.quality.metrics_reading_order import reading_order_score


ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "fixtures/quality/gate-policy.json"
TOLERANCE = 0.001
COMPLETE = {"citation_roundtrip", "stale_detection", "budget_correctness"}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fixture(path: str, expected: str) -> bytes:
    file = (ROOT / path).resolve()
    if not file.is_relative_to(ROOT):
        raise ValueError(f"Fixture path escapes repository: {path}")
    content = file.read_bytes()
    if file.suffix in {".json", ".md"}:
        content = content.replace(b"\r\n", b"\n")
    if _sha256(content) != expected:
        raise ValueError(f"Fixed fixture SHA-256 did not match: {path}")
    return content


def validate_policy(policy: dict[str, Any]) -> None:
    if policy["version"] != 1 or not policy["stable_layout"] or not policy["stable_retrieval"]:
        raise ValueError("The gate requires a supported policy with stable layout and retrieval fixtures.")
    manifest = json.loads(_fixture(policy["layout_manifest"], policy["layout_manifest_sha256"]))
    cases = {item["id"] for item in manifest["cases"]}
    stable, observations = set(policy["stable_layout"]), set(policy["observational_layout"])
    if stable & observations or stable | observations != cases:
        raise ValueError("Classify every layout fixture once as stable or observational.")
    for case in policy["stable_layout"].values():
        _fixture(case["source"], case["source_sha256"])
        _fixture(case["gold"], case["gold_sha256"])
    for case in policy["stable_retrieval"].values():
        _fixture(case["source"], case["sha256"])
        if not case["targets"]:
            raise ValueError("Every stable retrieval fixture needs a fixed citation target.")
    for group in ("stable_layout", "stable_retrieval"):
        for case in policy[group].values():
            if not case["metrics"]:
                raise ValueError("Every stable fixture needs a defined metric floor.")
            for name, threshold in case["metrics"].items():
                minimum = 1.0 if name in COMPLETE else 0.85
                if not minimum <= threshold["floor"] <= threshold["baseline"] <= 1.0:
                    raise ValueError(f"Invalid quality floor or baseline for {name}.")


def _clean_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def _matches_locator(receipt: dict, expected: dict) -> bool:
    actual = receipt.get("locator") or {}
    return all(actual.get(key) == value for key, value in expected.items())


def _score_retrieval(
    case_id: str, gold: dict[str, Any], policy: dict[str, Any], counter: TiktokenCounter,
) -> dict[str, Any]:
    content = _fixture(gold["source"], gold["sha256"])
    with TemporaryDirectory(prefix="documa-quality-") as folder:
        root = Path(folder)
        source = root / Path(gold["source"]).name
        source.write_bytes(content)
        prepared = process_document_tool(
            str(source), out=str(root / "out"), pdf_provider=policy["providers"]["pdf"],
            office_provider=policy["providers"]["office"], keyword_provider=policy["providers"]["keywords"],
        )
        if prepared["status"] != "ok":
            return {"case_id": case_id, "metrics": {}, "error": prepared.get("message", "Pipeline failed.")}
        ir = prepared["output_path"]
        hits = []
        for target in gold["targets"]:
            phrases = target["text_prefix"]
            result = search_blocks_tool(
                ir, target["query"], limit=5, granularity="mixed", max_response_tokens=policy["max_response_tokens"],
            )
            count = counter.count(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
            observed = {
                "query": target["query"], "expected_excerpt": phrases,
                "expected_locator": target["locator"], "token_count": count,
                "budget_valid": result.get("status") == "ok" and count <= policy["max_response_tokens"],
                "found": False, "citation_valid": False, "stale_detected": False,
            }
            for row in result.get("results", []):
                read = read_block_tool(ir, row["block_id"], include_evidence_receipt=True)
                if not _clean_text(read.get("content", "")).startswith(_clean_text(phrases)):
                    continue
                receipt = read.get("evidence_receipt", {})
                ref = receipt.get("evidence_id") or row["block_id"]
                cite = cite_block_tool(ir, ref, include_evidence_receipt=True)
                cited = cite.get("evidence_receipt", {})
                observed.update(
                    found=True, reference=ref, observed_locator=receipt.get("locator"),
                    observed_content_digest=receipt.get("content_digest"),
                    citation_valid=(
                        receipt.get("verification_state") == cited.get("verification_state") == "fresh"
                        and receipt.get("content_digest") == cited.get("content_digest") == target["content_digest"]
                        and receipt.get("source_digest") == cited.get("source_digest") == f"sha256:{gold['sha256']}"
                        and _matches_locator(receipt, target["locator"]) and _matches_locator(cited, target["locator"])
                    ),
                )
                break
            hits.append(observed)

        total = len(gold["targets"])
        metrics = {
            "recall_at_5": sum(item["found"] for item in hits) / total,
            "citation_roundtrip": sum(item["citation_valid"] for item in hits) / total,
            "budget_correctness": sum(item["budget_valid"] for item in hits) / total,
        }
        if gold.get("headings"):
            sections = [
                _clean_text(row.get("title", "")) for row in list_blocks_tool(ir)["blocks"]
                if row["type"] == "section"
            ]
            metrics["heading_recall"] = sum(
                any(title.startswith(_clean_text(heading)) for title in sections) for heading in gold["headings"]
            ) / len(gold["headings"])
        if gold.get("reading_order"):
            document = json.loads(Path(ir).read_text(encoding="utf-8"))
            metrics["reading_order"] = reading_order_score(gold["reading_order"], _ordered_block_texts(document))["score"]

        # Change the authorized fixture copy after indexing, without touching the checked-in input.
        with source.open("ab") as stream:
            stream.write(b"\n% Documa stale evidence regression probe\n")
        for hit in hits:
            if hit.get("reference"):
                stale = cite_block_tool(ir, hit["reference"], include_evidence_receipt=True).get("evidence_receipt", {})
                hit["stale_detected"] = (
                    stale.get("verification_state") == "stale" and stale.get("stale_reason") == "source_changed"
                )
        metrics["stale_detection"] = sum(item["stale_detected"] for item in hits) / total
        return {"case_id": case_id, "metrics": metrics, "queries": hits}


def _report_map(cases: Any) -> dict[str, dict]:
    if not isinstance(cases, list) or any(not isinstance(row, dict) or not isinstance(row.get("case_id"), str) for row in cases):
        raise ValueError("The quality report is missing valid case records.")
    indexed = {row["case_id"]: row for row in cases}
    if len(indexed) != len(cases):
        raise ValueError("The quality report contains duplicate case records.")
    return indexed


def _number(value: Any) -> bool:
    return type(value) in (int, float) and 0 <= value <= 1 and math.isfinite(value)


def _layout_scores(case: dict) -> dict[str, Any]:
    metrics = next((item["details"] for item in case.get("checks", []) if item["name"] == "quality_scores"), {})
    return {f"{metric}.{name}": value for metric, fields in metrics.items() for name, value in fields.items() if _number(value)}


def evaluate(policy: dict, layout_report: dict, retrieval_report: list) -> dict:
    layout = _report_map(layout_report.get("cases"))
    retrieval = _report_map(retrieval_report)
    if set(layout) != set(policy["stable_layout"]) | set(policy["observational_layout"]):
        raise ValueError("The layout report does not cover every policy fixture.")
    if set(retrieval) != set(policy["stable_retrieval"]):
        raise ValueError("The retrieval report does not cover every stable fixture.")
    if (
        layout_report.get("mode") != "quality" or layout_report.get("pdf_provider") != policy["providers"]["pdf"]
        or layout_report.get("keyword_provider") != policy["providers"]["keywords"]
    ):
        raise ValueError("The layout report was collected with a different quality configuration.")
    measurements = []
    for kind, expected, results in (
        ("layout", policy["stable_layout"], layout),
        ("retrieval", policy["stable_retrieval"], retrieval),
    ):
        for case_id, fixture in expected.items():
            actual = results[case_id]
            scores = _layout_scores(actual) if kind == "layout" else actual.get("metrics", {})
            for name, thresholds in fixture["metrics"].items():
                value = scores.get(name)
                above = _number(value) and value >= thresholds["floor"] and value + TOLERANCE >= thresholds["baseline"]
                measurements.append({
                    "kind": kind, "case_id": case_id, "metric": name, "actual": value,
                    **thresholds, "pass": bool(above and (kind != "layout" or actual.get("status") == "passed")),
                })
    observations = [
        {"case_id": name, "reason": reason, "status": layout[name].get("status"), "metrics": _layout_scores(layout[name])}
        for name, reason in policy["observational_layout"].items()
    ]
    failed = [item for item in measurements if not item["pass"]]
    return {"status": "PASS" if not failed else "FAIL", "stable_metrics": measurements, "failures": failed, "observations": observations}


def _git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(ROOT), *args], encoding="utf-8").strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, default=POLICY)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-commit")
    args = parser.parse_args()
    policy_bytes = args.policy.read_bytes().replace(b"\r\n", b"\n")
    policy = json.loads(policy_bytes)
    try:
        revision = _git("rev-parse", "HEAD")
        dirty = bool(_git("status", "--porcelain=v1", "--untracked-files=no"))
        if args.expected_commit and (args.expected_commit != revision or dirty):
            raise ValueError("The stable quality run must use the requested clean candidate commit.")
        validate_policy(policy)
        layout = run_fixture_benchmark(BenchmarkOptions(
            mode="quality", manifest_path=ROOT / policy["layout_manifest"],
            fixtures_dir=ROOT / "fixtures/pdf", gold_dir=ROOT / "fixtures/pdf/gold",
            pdf_provider=policy["providers"]["pdf"], keyword_provider=policy["providers"]["keywords"],
        ))
        counter = TiktokenCounter()
        set_token_counter(counter)
        retrieval = [_score_retrieval(case_id, gold, policy, counter) for case_id, gold in policy["stable_retrieval"].items()]
        report = {
            "commit": revision, "tracked_worktree_dirty": dirty, "policy_sha256": _sha256(policy_bytes),
            "layout": layout, "retrieval": retrieval, **evaluate(policy, layout, retrieval),
        }
        report["versions"] = {name: version(name) for name in ("PyMuPDF", "tiktoken", "python-docx")}
    except (OSError, ValueError, KeyError, PackageNotFoundError, subprocess.CalledProcessError) as exc:
        report = {"status": "INVALID", "error": str(exc), "policy_sha256": _sha256(policy_bytes)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Stable quality {report['status']} ({len(report.get('stable_metrics', []))} metrics)")
    for item in report.get("failures", []):
        print(f"{item['case_id']} {item['metric']}: actual={item['actual']} floor={item['floor']} baseline={item['baseline']}")
    if report.get("error"):
        print(report["error"])
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

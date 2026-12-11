"""Compile and verify a real, commit-pinned TypeScript SCIP index."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from documa.codegraph import CodeGraphError, clear_code_graph, code_context, read_code_evidence, sync_code_graph
from documa.codegraph.git_adapter import git_tree
from documa.core.token_counting import get_local_token_counter
from documa.interfaces import verify_evidence_tool

ROOT = Path(__file__).resolve().parents[1]


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output([
        "git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
        "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", f"core.hooksPath={root / '.git' / 'fixture-hooks'}", *args,
    ], encoding="utf-8", timeout=30).strip()


def run(package: Path) -> dict:
    counter = get_local_token_counter()
    if counter is None:
        raise RuntimeError("Prepare the local tokenizer cache before running the SCIP smoke test")
    metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
    binary = metadata["bin"]
    if isinstance(binary, dict):
        binary = binary["scip-typescript"]
    with tempfile.TemporaryDirectory(prefix="documa-scip-") as scratch:
        work = Path(scratch)
        root = work / "repo"
        shutil.copytree(ROOT / "tests/fixtures/codegraph/scip-typescript", root)
        _git(root, "init")
        _git(root, "add", "--", ".")
        _git(root, "commit", "-m", "Index TypeScript fixture")
        commit = _git(root, "rev-parse", "HEAD")
        index = work / "index.scip"
        subprocess.run(
            ["node", str(package / binary), "index", "--cwd", str(root), "--output", str(index), "--no-progress-bar"],
            check=True, capture_output=True, timeout=60,
        )
        blobs = git_tree(root, commit, lambda path: path.endswith(".ts"))
        manifest = {
            "commit": commit, "index_sha256": sha256(index.read_bytes()).hexdigest(),
            "files": {path: {"blob": entry.oid, "sha256": sha256((root / path).read_bytes()).hexdigest()}
                      for path, entry in blobs.items()},
        }
        manifest_path = work / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        store = work / "store"
        sync_options = {"store_dir": store, "scip_path": index, "scip_commit": commit, "source_manifest_path": manifest_path}
        indexed = json.loads(subprocess.check_output([
            sys.executable, "-B", "-X", "utf8", "-m", "documa.cli", "code-graph-sync", str(root),
            "--store-dir", str(store), "--scip-path", str(index), "--scip-commit", commit,
            "--source-manifest-path", str(manifest_path),
        ], encoding="utf-8", timeout=60))
        workspace = indexed["workspace_id"]
        assert indexed["scip"]["files"] == 3
        assert sync_code_graph(root, **sync_options)["scip"]["reused"]
        query_options = {"store_dir": store, "token_counter": counter, "view": "proof"}
        answer = code_context(workspace, "formatMeasurement", **query_options)
        assert answer["snapshot"]["revision"] == commit, answer
        kinds = {block["kind"] for block in answer["evidence"]}
        assert {"definition", "re_export", "reference"} <= kinds, answer
        definition = next(block for block in answer["evidence"] if block["kind"] == "definition")
        assert definition["path"] == "implementation.ts" and "function describe" in definition["text"]
        reference = next(block for block in answer["evidence"] if block["kind"] == "reference")
        span = reference["span"]
        assert reference["path"] == "consumer.ts"
        assert reference["text"][span["startColumn"]:span["endColumn"]] == "formatMeasurement", reference
        assert reference["column_encoding"] == "unicode-codepoint"
        assert reference["blob"] == blobs["consumer.ts"].oid
        receipt = read_code_evidence(workspace, [reference["block_id"]], store_dir=store,
                                     include_evidence_receipt=True)["blocks"][0]["evidence_receipt"]
        assert receipt["locator"]["commit"] == commit
        verified = verify_evidence_tool([{"claim_id": "precise", "refs": [{"receipt": receipt, "store_dir": str(store)}]}])
        assert verified["items"][0]["evidence_state"] == "valid", verified
        ambiguous = code_context(workspace, "describe", **{**query_options, "view": "map"})
        assert ambiguous["coverage"]["ambiguous"]
        assert {entry["path"] for entry in ambiguous["entries"]} == {"implementation.ts", "consumer.ts"}
        for filename in ("consumer.ts", "implementation.ts"):
            with (root / filename).open("a", encoding="utf-8") as stream:
                stream.write("\n// Changed after indexing\n")
        fallback = code_context(workspace, "formatMeasurement", **query_options)
        assert fallback["coverage"]["precise_index_fallback"] == "stale_worktree", fallback
        immutable = code_context(workspace, "formatMeasurement", head_ref=commit, **query_options)
        assert immutable["snapshot"]["revision"] == commit and immutable["evidence"], immutable
        limited = code_context(workspace, "formatMeasurement", head_ref=commit, total_max_tokens=1, **query_options)
        assert limited["evidence"] and all("text" not in item for item in limited["evidence"]), limited
        altered_files = {**manifest["files"], "consumer.ts": {**manifest["files"]["consumer.ts"], "sha256": "0" * 64}}
        manifest_path.write_text(json.dumps({**manifest, "files": altered_files}), encoding="utf-8")
        try:
            sync_code_graph(root, **sync_options)
        except CodeGraphError as exc:
            assert exc.code == "SCIP_SOURCE_MISMATCH", exc
        else:
            raise AssertionError("Mismatched source accepted")
        manifest_path.write_text(json.dumps({**manifest, "index_sha256": "0" * 64}), encoding="utf-8")
        try:
            sync_code_graph(root, **sync_options)
        except CodeGraphError as exc:
            assert exc.code == "SCIP_MANIFEST_INVALID", exc
        else:
            raise AssertionError("Mismatched manifest accepted")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        try:
            sync_code_graph(root, include=["consumer.ts"], **sync_options)
        except CodeGraphError as exc:
            assert exc.code == "SCIP_SCOPE_MISMATCH", exc
        else:
            raise AssertionError("Out-of-scope index accepted")
        assert code_context(workspace, "formatMeasurement", head_ref=commit, **query_options)["evidence"]
        assert clear_code_graph(workspace, store)["cleared"]
        sync_code_graph(root, store_dir=store)
        cleared = code_context(workspace, "formatMeasurement", head_ref=commit, **query_options)
        assert "precise_index" not in cleared["coverage"]
        return {
            "status": "ok", "producer": indexed["scip"]["producer"], "commit": commit,
            "manifest": manifest, "kinds": sorted(kinds), "response_tokens": answer["budget"]["used"],
            "checked": ["unicode_columns", "same_name_symbols", "worktree_staleness", "historical_read",
                        "receipt_revalidation", "source_digest_rejection", "manifest_rejection", "scope_rejection",
                        "evidence_budget", "reimport_reuse", "clear"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--indexer-package", type=Path, required=True, help="Installed @sourcegraph/scip-typescript package directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.indexer_package.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "producer": result["producer"], "output": str(args.output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

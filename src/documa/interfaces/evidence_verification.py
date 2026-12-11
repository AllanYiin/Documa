"""Revalidate groups of evidence against their indexed and current snapshots."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from typing import Any

from documa.codegraph import CodeGraphError, read_code_evidence
from documa.codegraph.query_store import open_code_graph
from documa.codegraph.repository import _metadata, archived_receipt
from documa.codegraph.schema.migrations import _version
from documa.collections.registry import DEFAULT_STORE_DIR
from documa.core.evidence import normalize_digest
from documa.interfaces import citation
from documa.interfaces.tools import (
    _block_id_prefix,
    _ensure_document_blocks,
    _load_document_with_receipt,
    _select_store,
)


_REF_KEYS = {
    "receipt",
    "ir_path",
    "current_ir_path",
    "block_id",
    "chunk_id",
    "workspace_id",
    "store_dir",
    "store_path",
}
_STATES = {
    "fresh": "valid",
    "stale": "stale",
    "unknown": "unknown",
    "missing": "missing",
}


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _without_nulls(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_nulls(item) for key, item in value.items() if item is not None
        }
    if isinstance(value, list):
        return [_without_nulls(item) for item in value]
    return value


def _ref(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Each evidence reference must be an object.")
    if "receipt_version" in value:
        value = {"receipt": value}
    if value.keys() - _REF_KEYS:
        raise ValueError("An evidence reference contains unknown fields.")
    value = {key: item for key, item in value.items() if item is not None}
    receipt = value.get("receipt")
    if any(not _is_text(item) for key, item in value.items() if key != "receipt"):
        raise ValueError("Evidence paths and identifiers must be non-empty strings.")
    if "store_path" in value and ("store_dir" in value or "workspace_id" in value):
        raise ValueError("A packed Collection reference cannot include a directory store or a Code Graph workspace.")
    if receipt is not None:
        if (
            not isinstance(receipt, dict)
            or type(receipt.get("receipt_version")) is not int
            or receipt["receipt_version"] != 1
        ):
            raise ValueError("Expected an evidence receipt with receipt_version 1.")
        if (
            receipt.get("source_kind") not in ("document", "codegraph")
            or not _is_text(receipt.get("source_id"))
            or not _is_text(receipt.get("evidence_id"))
            or not isinstance(receipt.get("locator"), dict)
        ):
            raise ValueError(
                "The evidence receipt is missing its source, identity, or locator."
            )
        for name in ("source_digest", "content_digest", "index_digest"):
            if (
                receipt.get(name) is not None
                and normalize_digest(receipt[name]) is None
            ):
                raise ValueError(f"The evidence receipt contains an invalid {name}.")
        if receipt["source_kind"] == "codegraph" and any(
            key in value for key in ("ir_path", "chunk_id", "current_ir_path", "store_path")
        ):
            raise ValueError(
                "A Code Graph receipt cannot be paired with a document locator."
            )
        if receipt["source_kind"] == "document" and "workspace_id" in value:
            raise ValueError(
                "A document receipt cannot be paired with a Code Graph workspace."
            )
        if "workspace_id" in value and receipt["source_id"] != value["workspace_id"]:
            raise ValueError("The receipt and workspace identifiers differ.")
        for key in ("chunk_id", "block_id"):
            if key in value and receipt["evidence_id"] != value[key]:
                raise ValueError("The receipt and evidence identifiers differ.")
    elif "workspace_id" in value:
        if "block_id" not in value or any(
            key in value for key in ("ir_path", "chunk_id", "current_ir_path")
        ):
            raise ValueError("A Code Graph reference needs workspace_id and block_id.")
    elif "ir_path" not in value or ("block_id" in value) == ("chunk_id" in value):
        raise ValueError(
            "A document reference needs ir_path and exactly one of block_id or chunk_id."
        )
    if receipt:
        value["receipt"] = {**receipt, "locator": _without_nulls(receipt["locator"])}
    return value


def _response(
    ref: dict[str, Any],
    state: str,
    reason: str,
    observed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    receipt = ref.get("receipt") or {}
    identity = {
        "source_kind": receipt.get("source_kind")
        or ("codegraph" if "workspace_id" in ref else "document"),
        "source_id": receipt.get("source_id")
        or ref.get("workspace_id")
        or ref.get("ir_path"),
        "evidence_id": receipt.get("evidence_id")
        or ref.get("block_id")
        or ref.get("chunk_id"),
    }
    return {
        "ref": identity,
        "verification_state": state,
        "reason": reason,
        **({"previous_index_digest": receipt.get("index_digest")} if receipt else {}),
        **({"receipt": observed} if observed is not None else {}),
    }


def _compare(
    ref: dict[str, Any], current: dict[str, Any], *, prior_verified: bool
) -> dict[str, Any]:
    previous = ref.get("receipt")
    state = current["verification_state"]
    if state != "fresh":
        return _response(
            ref, state, current["stale_reason"] or "verification_unavailable", current
        )
    if not previous:
        return _response(ref, "fresh", "verified", current)
    if previous.get("content_digest") is None:
        return _response(ref, "unknown", "prior_snapshot_unavailable", current)
    if previous["locator"] != current["locator"]:
        return _response(ref, "stale", "evidence_moved", current)
    if normalize_digest(previous.get("content_digest")) != current.get(
        "content_digest"
    ):
        return _response(ref, "stale", "evidence_changed", current)
    if not prior_verified:
        return _response(ref, "unknown", "prior_snapshot_unavailable", current)
    reason = (
        "unchanged"
        if previous.get("index_digest") == current["index_digest"]
        else "index_changed"
    )
    return _response(ref, "fresh", reason, current)


def _document_ref(ref: dict[str, Any]) -> dict[str, Any]:
    previous = ref.get("receipt")
    ir_path = ref.get("ir_path")
    store_dir = ref.get("store_dir", DEFAULT_STORE_DIR)
    reference_id = (
        (previous or {}).get("evidence_id")
        or ref.get("block_id")
        or ref.get("chunk_id")
    )
    if ir_path is None and previous["source_id"].startswith("doc-"):
        ir_path = previous["source_id"]
    if ir_path is None:
        return _response(ref, "unknown", "document_path_required")

    def observe(path):
        if ref.get("store_path") is not None:
            return _select_store(ref["store_path"]).document_evidence(path)
        return _load_document_with_receipt(path, True, store_dir)

    try:
        document, evidence = observe(ir_path)
    except FileNotFoundError:
        return _response(ref, "missing", "document_missing")
    except (OSError, ValueError, KeyError, RuntimeError):
        return _response(ref, "unknown", "document_unavailable")
    _ensure_document_blocks(document)
    is_chunk = "chunk_id" in ref or any(
        chunk.id == reference_id for chunk in document.chunks
    )
    original = evidence.receipt(
        *citation.evidence_details(document, reference_id, chunk=is_chunk)
    )
    if previous and previous["source_id"] != original["source_id"]:
        return _response(ref, "unknown", "source_identity_mismatch")
    prior_verified = bool(
        previous
        and previous["source_id"] == original["source_id"]
        and previous.get("source_digest") == original["source_digest"]
        and previous.get("index_digest")
        == original["index_digest"]
        == evidence.observed_index_digest
        and previous.get("content_digest") == original["content_digest"]
        and previous["locator"] == original["locator"]
        and original["content_digest"] is not None
    )
    current_path = ref.get("current_ir_path")
    if current_path is None:
        return _compare(ref, original, prior_verified=prior_verified)
    try:
        current_document, current_evidence = observe(current_path)
    except FileNotFoundError:
        return _response(ref, "missing", "document_missing")
    except (OSError, ValueError, KeyError, RuntimeError):
        return _response(ref, "unknown", "document_unavailable")
    _ensure_document_blocks(current_document)
    if document.source_name != current_document.source_name:
        return _response(ref, "unknown", "source_identity_mismatch")
    current_id = reference_id
    if is_chunk:
        candidates = [
            chunk.id
            for chunk in current_document.chunks
            if chunk.source_block_ids == original["locator"]["source_block_ids"]
        ]
        if len(candidates) > 1 and reference_id not in candidates:
            return _response(ref, "unknown", "locator_ambiguous")
        if len(candidates) == 1:
            current_id = candidates[0]
    else:
        prefix = _block_id_prefix(document)
        if prefix and reference_id.startswith(prefix):
            current_id = (
                _block_id_prefix(current_document) + reference_id[len(prefix) :]
            )
    receipt = current_evidence.receipt(
        *citation.evidence_details(current_document, current_id, chunk=is_chunk)
    )
    return _compare(ref, receipt, prior_verified=prior_verified)


def _prior_code_snapshot(
    workspace: str, store: str, previous: dict[str, Any], current: dict[str, Any]
) -> bool:
    if previous["locator"].get("kind") == "git_lines":
        # The existing Git reader revalidates the fixed commit, blob and span.
        return (
            current["locator"] == previous["locator"]
            and current["source_digest"] == previous.get("source_digest")
            and current["content_digest"] == previous.get("content_digest")
        )
    with closing(open_code_graph(workspace, store)) as connection:
        if _version(connection) == 1:
            metadata = _metadata(connection)
            return (
                metadata.get("receipt_index_digest") == previous.get("index_digest")
                and current["source_digest"] == previous.get("source_digest")
                and current["content_digest"] == previous.get("content_digest")
            )
        saved, block = archived_receipt(
            connection, previous.get("index_digest"), previous["evidence_id"]
        )
    if saved is None or block is None:
        return False
    locator = previous["locator"]
    return (
        saved["schema_version"] == previous.get("schema_version")
        and block["path"] == locator.get("path")
        and block["start_line"] == locator.get("start_line")
        and block["end_line"] == locator.get("end_line")
        and normalize_digest(block["content_hash"]) == previous.get("content_digest")
        and json.loads(saved["files_json"]).get(block["path"])
        == previous.get("source_digest")
    )


def _code_ref(ref: dict[str, Any]) -> dict[str, Any]:
    previous = ref.get("receipt")
    workspace = ref.get("workspace_id") or previous["source_id"]
    evidence_id = ref.get("block_id") or previous["evidence_id"]
    store = ref.get("store_dir", ".documa")
    try:
        current = read_code_evidence(
            workspace, [evidence_id], store_dir=store, include_evidence_receipt=True
        )
        receipt = current["blocks"][0]["evidence_receipt"]
        checked = (
            _prior_code_snapshot(workspace, store, previous, receipt)
            if previous
            else False
        )
        return _compare(ref, receipt, prior_verified=checked)
    except CodeGraphError as exc:
        if exc.receipt is not None:
            return _compare(ref, exc.receipt, prior_verified=False)
        state = (
            "missing"
            if exc.code in {"CODE_GRAPH_NOT_FOUND", "CODE_GRAPH_BLOCK_NOT_FOUND"}
            else "unknown"
        )
        return _response(ref, state, exc.code.casefold())
    except (OSError, ValueError, KeyError, IndexError, sqlite3.Error):
        return _response(ref, "unknown", "codegraph_unavailable")


def verify_evidence(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate the complete request before reading any source."""
    try:
        if not isinstance(items, list) or not 1 <= len(items) <= 50:
            raise ValueError("Provide 1 to 50 claim items.")
        staged = []
        seen = set()
        total = 0
        for item in items:
            if (
                not isinstance(item, dict)
                or item.keys() != {"claim_id", "refs"}
                or not _is_text(item["claim_id"])
            ):
                raise ValueError(
                    "Each claim item needs a non-empty claim_id and refs array."
                )
            claim = item["claim_id"]
            if claim in seen:
                raise ValueError("Claim identifiers must be unique.")
            seen.add(claim)
            refs = item["refs"]
            if not isinstance(refs, list) or not 1 <= len(refs) <= 20:
                raise ValueError("Provide 1 to 20 references per claim.")
            total += len(refs)
            if total > 200:
                raise ValueError("A request can check at most 200 references.")
            normalized = [_ref(value) for value in refs]
            staged.append(
                (
                    claim,
                    [
                        (
                            json.dumps(
                                ref,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                                allow_nan=False,
                            ),
                            ref,
                        )
                        for ref in normalized
                    ],
                )
            )
    except (ValueError, TypeError, RecursionError) as exc:
        return {
            "status": "error",
            "code": "VERIFY_EVIDENCE_INVALID",
            "message": str(exc),
        }

    verified: dict[str, dict[str, Any]] = {}
    claims = []
    for claim, refs in staged:
        rows = []
        for key, ref in refs:
            if key not in verified:
                receipt = ref.get("receipt") or {}
                is_code = (
                    "workspace_id" in ref or receipt.get("source_kind") == "codegraph"
                )
                verified[key] = _code_ref(ref) if is_code else _document_ref(ref)
            rows.append(verified[key])
        states = {_STATES[row["verification_state"]] for row in rows}
        claims.append(
            {
                "claim_id": claim,
                "evidence_state": next(iter(states)) if len(states) == 1 else "mixed",
                "refs": rows,
            }
        )
    return {"status": "ok", "items": claims}

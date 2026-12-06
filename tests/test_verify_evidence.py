"""Batch verification separates claim state from individual evidence freshness."""

from __future__ import annotations

import asyncio
import json

import pytest

from documa.codegraph import query_code_graph, read_code_evidence, sync_code_graph
from documa.interfaces import call_documa_tool, list_documa_tools, verify_evidence_tool
from documa.interfaces.mcp_server import create_mcp_server
from documa.interfaces.tools import (
    cite_block_tool,
    list_blocks_tool,
    process_document_tool,
    read_block_tool,
)


@pytest.fixture
def document_ref(tmp_path):
    source = tmp_path / "proof.md"
    source.write_text(
        "# Proof\n\nThe disputed text is original.\n\nOther content stays.\n",
        encoding="utf-8",
    )
    first = tmp_path / "first"
    assert (
        process_document_tool(str(source), out=str(first), keyword_provider="ngram")[
            "status"
        ]
        == "ok"
    )
    ir = first / "documa.ir.json"
    block = next(
        row["id"]
        for row in list_blocks_tool(str(ir))["blocks"]
        if row["type"] == "paragraph"
    )
    receipt = read_block_tool(str(ir), block, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    return source, str(ir), block, receipt


def single(ref):
    result = verify_evidence_tool([{"claim_id": "claim", "refs": [ref]}])
    assert result["status"] == "ok", result
    return result["items"][0]


def test_batch_preserves_order_and_per_reference_failures(
    document_ref, tmp_path, monkeypatch
):
    from documa.interfaces import evidence_verification as service

    _, ir, block, _ = document_ref
    calls = []
    read = service._load_document_with_receipt

    def tracked(path, include, store_dir):
        calls.append(path)
        return read(path, include, store_dir)

    monkeypatch.setattr(service, "_load_document_with_receipt", tracked)
    good = {"ir_path": ir, "block_id": block}
    lost = {"ir_path": str(tmp_path / "missing.json"), "block_id": block}
    rows = call_documa_tool(
        "documa_verify_evidence",
        {
            "items": [
                {"claim_id": "first", "refs": [good, lost, good]},
                {"claim_id": "second", "refs": [lost]},
            ],
        },
    )["structuredContent"]["items"]
    assert [row["claim_id"] for row in rows] == ["first", "second"]
    assert [row["evidence_state"] for row in rows] == ["mixed", "missing"]
    assert [ref["verification_state"] for ref in rows[0]["refs"]] == [
        "fresh",
        "missing",
        "fresh",
    ]
    assert calls == [ir, lost["ir_path"]]


def test_document_revalidation_identifies_unchanged_and_replaced_text(
    document_ref, tmp_path
):
    source, ir, block, receipt = document_ref
    prior = {"receipt": receipt, "ir_path": ir}
    assert single(prior)["evidence_state"] == "valid"
    same = source.read_text(encoding="utf-8").replace(
        "Other content stays.", "Other evidence changes."
    )
    source.write_text(same, encoding="utf-8")
    current = tmp_path / "current"
    assert (
        process_document_tool(str(source), out=str(current), keyword_provider="ngram")[
            "status"
        ]
        == "ok"
    )
    observed = single({**prior, "current_ir_path": str(current / "documa.ir.json")})[
        "refs"
    ][0]
    assert observed["verification_state"] == "fresh"
    assert observed["reason"] == "index_changed"
    assert observed["previous_index_digest"] != observed["receipt"]["index_digest"]

    source.write_text(same.replace("is original.", "has changed."), encoding="utf-8")
    assert (
        process_document_tool(str(source), out=str(current), keyword_provider="ngram")[
            "status"
        ]
        == "ok"
    )
    changed = single({**prior, "current_ir_path": str(current / "documa.ir.json")})[
        "refs"
    ][0]
    assert (changed["verification_state"], changed["reason"]) == (
        "stale",
        "evidence_changed",
    )


def test_remote_and_legacy_document_verification_remain_unknown(document_ref):
    _, ir, block, _ = document_ref
    with open(ir, encoding="utf-8") as handle:
        payload = json.load(handle)
    payload["metadata"]["source_access"] = {
        "kind": "http_pdf",
        "source_url": "https://example.test/proof.pdf",
    }
    with open(ir, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    current = cite_block_tool(ir, block, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert current["stale_reason"] == "remote_not_revalidated"
    result = single({"ir_path": ir, "block_id": block})["refs"][0]
    assert (
        result["verification_state"] == "unknown"
        and result["reason"] == "remote_not_revalidated"
    )


def test_worktree_revalidation_uses_archived_receipt_and_current_position(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    path = root / "app.py"
    body = "def target():\n    return 'original'\n"
    path.write_bytes(body.encode("utf-8"))
    store = str(tmp_path / "index")
    initial = sync_code_graph(root, store_dir=store)
    workspace = initial["workspace_id"]
    query = query_code_graph(workspace, symbols=["app.target"], store_dir=store)
    block = query["nodes"][0]["nodeId"]
    receipt = read_code_evidence(
        workspace, [block], store_dir=store, include_evidence_receipt=True
    )["blocks"][0]["evidence_receipt"]
    reference = {"receipt": receipt, "store_dir": store}
    assert single(reference)["evidence_state"] == "valid"

    (root / "unrelated.py").write_bytes(b"X = 1\n")
    sync_code_graph(root, store_dir=store)
    rerun = single(reference)["refs"][0]
    assert (rerun["verification_state"], rerun["reason"]) == ("fresh", "index_changed")
    assert receipt["index_digest"] == rerun["previous_index_digest"]
    unrecorded = {**receipt, "index_digest": "sha256:" + "0" * 64}
    reason = single({**reference, "receipt": unrecorded})["refs"][0]
    assert (reason["verification_state"], reason["reason"]) == (
        "unknown",
        "prior_snapshot_unavailable",
    )

    path.write_bytes(("# heading\n" + body).encode("utf-8"))
    sync_code_graph(root, store_dir=store)
    moved = single(reference)["refs"][0]
    assert (moved["verification_state"], moved["reason"]) == ("stale", "evidence_moved")
    path.unlink()
    assert single(reference)["evidence_state"] == "missing"


@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"claim_id": "", "refs": [{}]}],
        [{"claim_id": "dup", "refs": [{"ir_path": "x", "block_id": "y"}]}] * 2,
        [
            {
                "claim_id": "x",
                "refs": [
                    {"workspace_id": "x", "ir_path": "different", "block_id": "y"}
                ],
            }
        ],
        [{"claim_id": "bad", "refs": [{}] * 21}],
        [
            {"claim_id": str(index), "refs": [{"ir_path": "x", "block_id": "y"}] * 20}
            for index in range(11)
        ],
    ],
)
def test_invalid_batch_is_rejected_before_reading(items, monkeypatch):
    from documa.interfaces import evidence_verification as service

    def unavailable(*_args, **_kwargs):
        raise AssertionError("An invalid batch attempted to read evidence.")

    monkeypatch.setattr(service, "_document_ref", unavailable)
    monkeypatch.setattr(service, "_code_ref", unavailable)
    assert verify_evidence_tool(items)["code"] == "VERIFY_EVIDENCE_INVALID"


def test_verify_evidence_tool_visibility_and_schema():
    name = "documa_verify_evidence"
    assert name not in [tool["name"] for tool in list_documa_tools("agent")]
    assert name in [tool["name"] for tool in list_documa_tools("advanced")]

    async def list_advanced():
        return await create_mcp_server("advanced").list_tools()

    schema = next(
        tool.model_dump(by_alias=True)["inputSchema"]
        for tool in asyncio.run(list_advanced())
        if tool.name == name
    )
    assert schema["properties"]["items"]["maxItems"] == 50

"""Receipt state and manifest compatibility across document and code evidence."""

from __future__ import annotations

import json

import pytest

from documa.cli import main
from documa.core.evidence import (
    canonical_index_digest,
    make_evidence_receipt,
    sha256_digest,
)
from documa.interfaces import call_documa_tool
from documa.interfaces import token_counting
from documa.interfaces.tools import (
    cite_block_tool,
    cite_chunk_tool,
    index_collection_tool,
    ingest_document_tool,
    list_blocks_tool,
    process_document_tool,
    read_block_tool,
    read_blocks_tool,
    render_citation_tool,
    search_collection_tool,
    verify_citations_tool,
    verify_evidence_tool,
)


def test_canonical_index_manifest_is_order_invariant_and_tracks_configuration():
    a = sha256_digest(b"a")
    b = sha256_digest(b"b")
    kwargs = {
        "scope": {"roots": ["src"]},
        "configuration": {"parser": "v1", "features": True},
    }
    baseline = canonical_index_digest(
        "codegraph", "1", {"a.py": a, "b.py": b}, **kwargs
    )
    assert baseline == canonical_index_digest(
        "codegraph",
        "1",
        {"b.py": b, "a.py": a},
        scope=kwargs["scope"],
        configuration={"features": True, "parser": "v1"},
    )
    assert baseline != canonical_index_digest(
        "codegraph", "2", {"a.py": a, "b.py": b}, **kwargs
    )
    assert baseline != canonical_index_digest(
        "codegraph", "1", {"a.py": b, "b.py": b}, **kwargs
    )
    assert baseline != canonical_index_digest(
        "codegraph",
        "1",
        {"a.py": a, "b.py": b},
        scope=kwargs["scope"],
        configuration={"features": True, "parser": "v2"},
    )


@pytest.mark.parametrize(
    ("changes", "state", "reason"),
    [
        ({}, "fresh", None),
        (
            {"observed_source_digest": sha256_digest(b"edited")},
            "stale",
            "source_changed",
        ),
        ({"evidence_changed": True}, "stale", "evidence_changed"),
        (
            {"observed_index_digest": sha256_digest(b"reindexed")},
            "stale",
            "index_changed",
        ),
        ({"source_digest": None}, "unknown", "snapshot_unavailable"),
        (
            {
                "observed_source_digest": None,
                "unavailable_reason": "remote_not_revalidated",
            },
            "unknown",
            "remote_not_revalidated",
        ),
        (
            {"observed_source_digest": None, "unavailable_reason": "source_forbidden"},
            "unknown",
            "source_forbidden",
        ),
        (
            {"observed_source_digest": None, "unavailable_reason": "source_missing"},
            "missing",
            "source_missing",
        ),
        (
            {"content_digest": None, "unavailable_reason": "evidence_missing"},
            "missing",
            "evidence_missing",
        ),
    ],
)
def test_receipt_distinguishes_unavailable_and_mismatched_evidence(
    changes, state, reason
):
    original = sha256_digest(b"source")
    defaults = {
        "source_kind": "document",
        "source_id": "doc-123",
        "evidence_id": "block-24",
        "locator": {"kind": "page", "page": 4},
        "source_digest": original[7:].upper(),
        "observed_source_digest": original,
        "index_digest": sha256_digest(b"index"),
        "content_digest": sha256_digest("來源原文".encode("utf-8")),
        "schema_version": "0.2",
    }
    result = make_evidence_receipt(**{**defaults, **changes})
    assert result["verification_state"] == state
    assert result["stale_reason"] == reason
    assert result["source_digest"] == (
        None if changes.get("source_digest", original) is None else original
    )
    assert result["content_encoding"] == "utf-8"


@pytest.fixture
def saved_document(tmp_path):
    source = tmp_path / "original.md"
    source.write_text("# 原始規格\n\n原文內容與引文。\n", encoding="utf-8")
    destination = tmp_path / "out"
    result = process_document_tool(
        str(source), out=str(destination), keyword_provider="ngram"
    )
    assert result["status"] == "ok", result
    ir_path = destination / "documa.ir.json"
    blocks = list_blocks_tool(str(ir_path))["blocks"]
    selected = next(block["id"] for block in blocks if block["type"] == "paragraph")
    return source, ir_path, selected


def test_document_receipt_round_trip_matches_source_and_cli(saved_document, capsys):
    source, ir, block_id = saved_document
    legacy = read_block_tool(str(ir), block_id)
    assert "evidence_receipt" not in legacy
    with_receipt = call_documa_tool(
        "documa_read_block",
        {
            "ir_path": str(ir),
            "block_id": block_id,
            "include_evidence_receipt": True,
        },
    )["structuredContent"]
    receipt = with_receipt["evidence_receipt"]
    assert receipt["verification_state"] == "fresh"
    assert receipt["source_digest"] == sha256_digest(source.read_bytes())
    assert receipt["content_digest"] == sha256_digest(
        "原文內容與引文。".encode("utf-8")
    )
    assert receipt["locator"]["kind"] == "structure"
    assert receipt["source_digest"] == receipt["observed_source_digest"]

    assert (
        main(
            [
                "cite-block",
                str(ir),
                "--id",
                receipt["evidence_id"],
                "--include-evidence-receipt",
            ]
        )
        == 0
    )
    cli = json.loads(capsys.readouterr().out)["evidence_receipt"]
    assert cli["evidence_id"] == receipt["evidence_id"]
    assert cli["index_digest"] == receipt["index_digest"]
    assert cli["content_digest"] == receipt["content_digest"]

    chunk_id = json.loads(ir.read_text(encoding="utf-8"))["chunks"][0]["id"]
    cite_chunk = cite_chunk_tool(str(ir), chunk_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    render = render_citation_tool(str(ir), chunk_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert cite_chunk["verification_state"] == render["verification_state"] == "fresh"
    assert cite_chunk["evidence_id"] == render["evidence_id"] == chunk_id


def test_document_receipt_revalidates_changed_moved_and_missing_sources(saved_document):
    source, ir, block_id = saved_document
    before = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    original = source.read_bytes()
    source.write_bytes(original.replace("原文".encode(), "改文".encode()))
    changed = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert (changed["verification_state"], changed["stale_reason"]) == (
        "stale",
        "source_changed",
    )
    assert changed["index_digest"] == before["index_digest"]
    assert changed["content_digest"] == before["content_digest"]
    assert changed["observed_source_digest"] == sha256_digest(source.read_bytes())

    source.write_bytes(original)
    payload = json.loads(ir.read_text(encoding="utf-8"))
    payload["pages"][0]["blocks"][-1]["order_index"] += 1
    ir.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    changed = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert (changed["verification_state"], changed["stale_reason"]) == (
        "stale",
        "index_changed",
    )

    source.unlink()
    missing = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert (missing["verification_state"], missing["stale_reason"]) == (
        "missing",
        "source_missing",
    )


def test_document_receipt_reads_legacy_remote_and_outside_scope_as_unknown(
    saved_document,
):
    source, ir, block_id = saved_document
    payload = json.loads(ir.read_text(encoding="utf-8"))
    snapshot = payload["metadata"].pop("evidence_snapshot")
    ir.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    legacy = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert (legacy["verification_state"], legacy["stale_reason"]) == (
        "unknown",
        "snapshot_unavailable",
    )

    payload["metadata"]["source_access"] = {
        "sha256": sha256_digest(source.read_bytes())
    }
    ir.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    remote = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert (remote["verification_state"], remote["stale_reason"]) == (
        "unknown",
        "remote_not_revalidated",
    )
    assert remote["observed_source_digest"] is None

    del payload["metadata"]["source_access"]
    snapshot["relative_source"] = "../outside.txt"
    payload["metadata"]["evidence_snapshot"] = snapshot
    ir.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    forbidden = cite_block_tool(str(ir), block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert (forbidden["verification_state"], forbidden["stale_reason"]) == (
        "unknown",
        "source_forbidden",
    )
    assert forbidden["observed_source_digest"] is None


def test_document_receipt_respects_complete_response_budget(saved_document):
    _, ir, block_id = saved_document
    counter = token_counting.get_token_counter()
    if counter is None:
        pytest.skip("real token counter unavailable")
    for payload in (
        read_block_tool(
            str(ir), block_id, max_tokens=640, include_evidence_receipt=True
        ),
        read_blocks_tool(
            str(ir), [block_id], total_max_tokens=640, include_evidence_receipt=True
        ),
    ):
        assert payload["status"] == "ok", payload
        assert (
            counter.count(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            )
            <= 640
        )
    capped = read_block_tool(
        str(ir), block_id, max_tokens=55, include_evidence_receipt=True
    )
    assert capped["code"] == "EVIDENCE_BUDGET_TOO_SMALL"
    missing = read_block_tool(str(ir), "missing-id", max_tokens=55, include_evidence_receipt=True)
    assert missing["code"] == "EVIDENCE_BUDGET_TOO_SMALL"
    assert "evidence_receipt" not in missing


def test_document_receipt_never_certifies_source_changed_during_processing(
    tmp_path, monkeypatch
):
    from documa.pipeline import document_processing

    original_runner = document_processing.run_default_pipeline

    def process_then_change(document, context, **options):
        completed = original_runner(document, context, **options)
        source.write_text("# changed\n\nNew text.\n", encoding="utf-8")
        return completed

    source = tmp_path / "original.md"
    source.write_text("# Original\n\nOriginal text.\n", encoding="utf-8")
    monkeypatch.setattr(
        document_processing, "run_default_pipeline", process_then_change
    )
    result = process_document_tool(
        str(source), out=str(tmp_path / "out"), keyword_provider="ngram"
    )
    ir_path = result["output_path"]
    block = next(
        block
        for block in list_blocks_tool(ir_path)["blocks"]
        if block["type"] == "paragraph"
    )
    receipt = cite_block_tool(ir_path, block["id"], include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert receipt["verification_state"] == "unknown"
    assert receipt["stale_reason"] == "snapshot_unavailable"
    assert receipt["source_digest"] is None


def test_registered_document_receipt_uses_the_registered_source_and_id(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "registered.md"
    source.write_text(
        "# Registered\n\nEvidence from the registered source.\n", encoding="utf-8"
    )
    ingest = ingest_document_tool(
        str(source), keyword_provider="ngram", update_index=False
    )
    assert ingest["status"] == "ok", ingest
    document_id = ingest["document_id"]
    block_id = next(
        block["id"]
        for block in list_blocks_tool(document_id)["blocks"]
        if block["type"] == "paragraph"
    )

    receipt = read_block_tool(document_id, block_id, include_evidence_receipt=True)[
        "evidence_receipt"
    ]
    assert receipt["source_id"] == document_id
    assert receipt["verification_state"] == "fresh"
    assert receipt["source_digest"] == sha256_digest(source.read_bytes())


def test_collection_read_and_verify_keep_the_explicit_registry(tmp_path, capsys):
    counter = token_counting.get_token_counter()
    if counter is None:
        pytest.skip("real token counter unavailable")
    source = tmp_path / "registered.md"
    source.write_text("# Registered\n\nEvidence from the registered source.\n", encoding="utf-8")
    store = str(tmp_path / "custom-store")
    ingest = ingest_document_tool(str(source), store_dir=store, keyword_provider="ngram")
    document_id = ingest["document_id"]
    assert index_collection_tool(store)["status"] == "ok"
    search = search_collection_tool('"registered source"', store_dir=store)
    action = search["recommended_next"]["actions"][0]
    arguments = action["arguments"]
    assert arguments["store_dir"] == store
    assert arguments["ir_path"] == document_id

    result = call_documa_tool(action["tool"], {
        **arguments, "include_evidence_receipt": True,
    })["structuredContent"]
    assert result["content"] == "Evidence from the registered source."
    receipt = result["evidence_receipt"]
    assert receipt["source_id"] == document_id
    assert receipt["verification_state"] == "fresh"
    block_ids = [arguments["block_id"]]
    assert verify_citations_tool(document_id, block_ids, store_dir=store)["overall_valid"]
    assert verify_evidence_tool([
        {"claim_id": "registered", "refs": [{"receipt": receipt, "store_dir": store}]},
    ])["items"][0]["evidence_state"] == "valid"

    assert main(["read-blocks", document_id, "--store-dir", store, "--id", block_ids[0]]) == 0
    assert json.loads(capsys.readouterr().out)["results"][0]["content"] == result["content"]

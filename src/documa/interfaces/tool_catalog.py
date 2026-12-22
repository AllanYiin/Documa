"""Ordered built-in tool declarations and their public exposure policy."""

from __future__ import annotations

from argparse import BooleanOptionalAction, SUPPRESS
from typing import Any

from documa.core.search_filters import BLOCK_TYPES, DOC_REGIONS
from documa.interfaces.citation import CITATION_STYLES
from documa.interfaces.tool_spec import CliArgument, CliMapping, ToolSpec


def _status_output_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_id": {"type": "string"},
            "output_path": {"type": ["string", "null"]},
        },
        "required": ["status"],
    }


_CITATION_STYLE = {
    "type": "string",
    "enum": list(CITATION_STYLES),
    "default": "page-bbox",
}
_EVIDENCE_PROFILES = frozenset({"agent", "advanced", "admin"})


_INCLUDE_EVIDENCE_RECEIPT = {
    "type": "boolean",
    "default": False,
    "description": "Include the verified source and index receipt in the response.",
}
_EVIDENCE_RECEIPT_FLAG = CliArgument(
    "include_evidence_receipt",
    ("--include-evidence-receipt",),
    "Read evidence with a source and index receipt.",
    options={"action": "store_true"},
)
_EVIDENCE_RECEIPT_FIELDS = {
    "receipt_version": {"const": 1},
    "source_kind": {"type": "string"},
    "source_id": {"type": "string"},
    "evidence_id": {"type": "string"},
    "locator": {"type": "object"},
    "source_digest": {"type": ["string", "null"]},
    "observed_source_digest": {"type": ["string", "null"]},
    "content_digest": {"type": ["string", "null"]},
    "content_encoding": {"const": "utf-8"},
    "index_digest": {"type": ["string", "null"]},
    "schema_version": {"type": "string"},
    "generated_at": {"type": ["string", "null"]},
    "checked_at": {"type": "string"},
    "verification_state": {"enum": ["fresh", "stale", "unknown", "missing"]},
    "stale_reason": {"type": ["string", "null"]},
}
_EVIDENCE_RECEIPT_SCHEMA = {
    "type": "object",
    "properties": _EVIDENCE_RECEIPT_FIELDS,
    "required": list(_EVIDENCE_RECEIPT_FIELDS),
}
_EVIDENCE_ITEMS = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA},
    },
}


CITE_BLOCK = ToolSpec(
    name="documa_cite_block",
    title="Cite a document block",
    description=(
        "Resolve a block id to its citation: page label, bounding boxes, source excerpt, "
        "and a formatted citation string."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "include_evidence_receipt": _INCLUDE_EVIDENCE_RECEIPT,
            "block_id": {"type": "string"},
            "style": _CITATION_STYLE,
        },
        "required": ["ir_path", "block_id"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA,
            "block_id": {"type": "string"},
            "page_label": {"type": "string"},
            "grounding": {"type": "string"},
            "bboxes": {"type": "array"},
            "excerpt": {"type": "string"},
            "citation_string": {"type": "string"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="cite_block_tool",
    profiles=_EVIDENCE_PROFILES,
    cli_mapping=CliMapping(
        command="cite-block",
        help="Return page/bbox citation for a block id.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument(
                "block_id", ("--id",), "Block id (document block or page block)."
            ),
            CliArgument("style", ("--style",)),
            _EVIDENCE_RECEIPT_FLAG,
        ),
    ),
    mcp_description="Build a stable citation record with a bounded excerpt for one block.",
    mcp_order=17,
)

CITE_CHUNK = ToolSpec(
    name="documa_cite_chunk",
    title="Cite a RAG chunk",
    description=(
        "Resolve a chunk id to its citation: page label, bounding boxes, excerpt, heading path, "
        "and the source blocks it was built from."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "include_evidence_receipt": _INCLUDE_EVIDENCE_RECEIPT,
            "chunk_id": {"type": "string"},
            "style": _CITATION_STYLE,
        },
        "required": ["ir_path", "chunk_id"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA,
            "chunk_id": {"type": "string"},
            "page_label": {"type": "string"},
            "grounding": {"type": "string"},
            "bboxes": {"type": "array"},
            "excerpt": {"type": "string"},
            "source_blocks": {"type": "array"},
            "citation_string": {"type": "string"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="cite_chunk_tool",
    profiles=_EVIDENCE_PROFILES,
    cli_mapping=CliMapping(
        command="cite-chunk",
        help="Return page/bbox citation for a chunk id.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument("chunk_id", ("--id",), "Chunk id."),
            CliArgument("style", ("--style",)),
            _EVIDENCE_RECEIPT_FLAG,
        ),
    ),
)

RENDER_CITATION = ToolSpec(
    name="documa_render_citation",
    title="Render a citation string",
    description="Render a formatted citation string for a chunk id or block id in the requested style.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "include_evidence_receipt": _INCLUDE_EVIDENCE_RECEIPT,
            "ref_id": {"type": "string"},
            "style": _CITATION_STYLE,
        },
        "required": ["ir_path", "ref_id"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA,
            "ref_id": {"type": "string"},
            "style": {"type": "string"},
            "citation_string": {"type": "string"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="render_citation_tool",
    profiles=_EVIDENCE_PROFILES,
    mcp_description="Render a citation string for a block or chunk reference.",
    mcp_order=18,
)

SOURCE_WINDOW = ToolSpec(
    name="documa_source_window",
    title="Read blocks around a block",
    description="Return the neighboring blocks (by reading order) around a block id for extra context.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "block_id": {"type": "string"},
            "before": {"type": "integer", "minimum": 0, "default": 1},
            "after": {"type": "integer", "minimum": 0, "default": 1},
        },
        "required": ["ir_path", "block_id"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "block_id": {"type": "string"},
            "window": {"type": "array"},
            "warnings": {"type": "array"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="source_window_tool",
    profiles=_EVIDENCE_PROFILES,
    cli_mapping=CliMapping(
        command="source-window",
        help="Read neighboring blocks around a block id.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument("block_id", ("--id",), "Block id."),
            CliArgument("before", ("--before",), "Blocks before the target."),
            CliArgument("after", ("--after",), "Blocks after the target."),
        ),
    ),
    mcp_description="Read neighbor blocks around a hit in reading order, without another search.",
    mcp_order=19,
)

VERIFY_CITATIONS = ToolSpec(
    name="documa_verify_citations",
    title="Verify cited block ids",
    description=(
        "Check that every cited block id exists in the document and carries a page reference. "
        "This is an id-existence check, not semantic answer verification."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "ir_path": {"type": "string"},
            "store_dir": {"type": ["string", "null"]},
            "block_ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["ir_path", "block_ids"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "items": {"type": "array"},
            "overall_valid": {"type": "boolean"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="verify_citations_tool",
    profiles=_EVIDENCE_PROFILES,
    mcp_description="Check that cited block ids exist and carry a page reference.",
    mcp_order=20,
)


_FRAGMENT_COMMON = {
    "block_id": {"type": "string", "minLength": 1, "maxLength": 300},
    "source_block_id": {"type": ["string", "null"], "minLength": 1, "maxLength": 300},
    "quote": {"type": ["string", "null"], "minLength": 1, "maxLength": 600},
}
_FRAGMENT_SELECTORS = {
    "text": (
        {
            "quote": {**_FRAGMENT_COMMON["quote"], "type": "string"},
            "start_char": {"type": ["integer", "null"], "minimum": 0},
            "end_char": {"type": ["integer", "null"], "minimum": 1},
        },
        ["quote"],
    ),
    "table_cell": (
        {axis: {"type": "integer", "minimum": 1} for axis in ("row", "column")},
        ["row", "column"],
    ),
    "formula": (
        {"formula_number": {"type": "string", "minLength": 1, "maxLength": 24}},
        ["formula_number"],
    ),
}
VERIFY_CITATION_FRAGMENTS = ToolSpec(
    name="documa_verify_citation_fragments",
    title="Verify exact citation fragments",
    description=(
        "Locate raw text in a source block, verify a quoted table cell using 1-based row and column, "
        "or check the extraction status of a numbered formula. Offsets are zero-based Unicode "
        "code points with an exclusive end. Each result reports its state and available location."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "ir_path": {"type": "string"},
            "store_dir": {"type": ["string", "null"]},
            "checks": {
                "type": "array", "minItems": 1, "maxItems": 30,
                "items": {
                    "anyOf": [
                        {
                            "type": "object", "additionalProperties": False,
                            "properties": {"kind": {"const": kind}, **_FRAGMENT_COMMON, **properties},
                            "required": ["kind", "block_id", *required],
                        }
                        for kind, (properties, required) in _FRAGMENT_SELECTORS.items()
                    ],
                },
            },
        },
        "required": ["ir_path", "checks"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"}, "items": {"type": "array"}, "elapsed_ms": {"type": "number"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="verify_citation_fragments_tool",
    profiles=_EVIDENCE_PROFILES,
    mcp_order=37,
    typed_schema_fields=("checks",),
    cli_mapping=CliMapping(
        command="verify-citation-fragments",
        help="Check exact text fragments, table cells, and formula locators.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("ir_path", help="IR JSON path or registry document id."),
            CliArgument("checks", ("--checks-json",), "JSON array of fragment checks.", decode_json=True),
            CliArgument("store_dir", ("--store-dir",)),
        ),
        order=13,
    ),
)


_OPTIONAL_STRING = {"type": ["string", "null"]}
_OPTIONAL_POSITION = {"type": ["integer", "null"], "minimum": 1}
_VERIFICATION_LOCATOR = {
    "type": "object",
    "properties": {
        "kind": {"type": "string"},
        **{name: _OPTIONAL_STRING for name in ("path", "commit")},
        **{name: _OPTIONAL_POSITION for name in ("page", "start_line", "end_line")},
        "pages": {"type": ["array", "null"], "items": {"type": "integer"}},
        "source_block_ids": {"type": ["array", "null"], "items": {"type": "string"}},
        "positions": {
            "type": ["array", "null"],
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string"},
                    "ordinal": _OPTIONAL_POSITION,
                    "label": _OPTIONAL_STRING,
                },
                "required": ["kind"],
            },
        },
    },
    "required": ["kind"],
}
_VERIFICATION_RECEIPT = {
    **_EVIDENCE_RECEIPT_SCHEMA,
    "properties": {**_EVIDENCE_RECEIPT_FIELDS, "locator": _VERIFICATION_LOCATOR},
}
_VERIFICATION_REFERENCE = {
    "anyOf": [
        _VERIFICATION_RECEIPT,
        {
            "type": "object",
            "properties": {
                **{
                    name: _OPTIONAL_STRING
                    for name in (
                        "ir_path",
                        "current_ir_path",
                        "block_id",
                        "chunk_id",
                        "workspace_id",
                        "store_dir",
                        "store_path",
                    )
                },
                "receipt": {"anyOf": [_VERIFICATION_RECEIPT, {"type": "null"}]},
            },
        },
    ],
}
VERIFY_EVIDENCE = ToolSpec(
    name="documa_verify_evidence",
    title="Batch-revalidate claim evidence",
    description="Check indexed document and Code Graph evidence references against their current sources. Accepts 1–50 claims and at most 200 references.",
    input_schema={
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "minItems": 1,
                "maxItems": 50,
                "items": {
                    "type": "object",
                    "properties": {
                        "claim_id": {"type": "string", "minLength": 1},
                        "refs": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 20,
                            "items": _VERIFICATION_REFERENCE,
                        },
                    },
                    "required": ["claim_id", "refs"],
                },
            },
        },
        "required": ["items"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "claim_id": {"type": "string"},
                        "evidence_state": {
                            "enum": ["valid", "stale", "unknown", "missing", "mixed"]
                        },
                        "refs": {"type": "array"},
                    },
                },
            },
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="verify_evidence_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_description="Revalidate claim evidence against the indexed and current source snapshots.",
    mcp_order=36,
    typed_schema_fields=("items",),
)


PARSE = ToolSpec(
    name="documa_parse",
    title="Parse document into Documa IR",
    description="Parse a local document, HTTP(S) PDF URL or Google Drive PDF link. For connector files, pass workspace_path or HTTP(S) download URL as source and canonical Drive URL as source_url; opaque file_uri needs host materialization.",
    input_schema={
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "description": "Local path, HTTP(S) PDF download, or Google Drive PDF link.",
            },
            "source_url": {
                "type": ["string", "null"],
                "description": "Canonical URL for a materialized PDF or temporary HTTP(S) download.",
            },
            "out": {"type": ["string", "null"]},
            "lang": {"type": "string", "default": "auto"},
            "pdf_provider": {
                "type": "string",
                "enum": ["auto", "rust", "pymupdf"],
                "default": "auto",
            },
            "office_provider": {
                "type": "string",
                "enum": ["auto", "rust", "python"],
                "default": "auto",
            },
        },
        "required": ["source"],
    },
    output_schema=_status_output_schema(),
    annotations={"readOnlyHint": False},
    handler_name="parse_document_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_parameters=(
        "source",
        "out",
        "lang",
        "pdf_provider",
        "office_provider",
        "source_url",
    ),
    mcp_order=0,
    mcp_description=(
        "Parse a local document, HTTP(S) PDF URL or Google Drive PDF link into IR.\n"
        "\n"
        "        For a private Drive connector file, materialize file_uri first; pass its\n"
        "        workspace_path (or HTTP(S) download URL) as source and canonical Drive\n"
        "        link as source_url.\n"
        "        "
    ),
    cli_mapping=CliMapping(
        command="parse",
        help="Parse a document into Documa IR.",
        arguments=(
            CliArgument(
                "source",
                help="Local document path, HTTP(S) PDF URL, or Google Drive PDF link.",
            ),
            CliArgument(
                "source_url",
                ("--source-url",),
                "Canonical source URL for a materialized PDF or temporary download URL.",
            ),
            CliArgument("out", ("--out",), "Output directory."),
            CliArgument("lang", ("--lang",), "Comma-separated language hints."),
            CliArgument(
                "progress",
                ("--progress",),
                options={"default": "text", "choices": ["text", "jsonl"]},
            ),
            CliArgument("pdf_provider", ("--pdf-provider",)),
            CliArgument("office_provider", ("--office-provider",)),
        ),
        before="block-demo",
    ),
)


EXPORT = ToolSpec(
    name="documa_export",
    title="Export Documa IR",
    description="Export Documa IR as JSON, Markdown, RAG JSON chunks, or block JSON.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "format": {
                "type": "string",
                "enum": ["json", "markdown", "rag-json", "block-json"],
            },
            "out": {"type": ["string", "null"]},
            "max_chars": {"type": "integer", "minimum": 1},
        },
        "required": ["ir_path"],
    },
    output_schema=_status_output_schema(),
    annotations={"readOnlyHint": False},
    handler_name="export_document_tool",
    profiles=frozenset({"admin"}),
    mcp_order=3,
    mcp_description="Export Documa IR as JSON, Markdown, RAG JSON, or block JSON.",
    cli_mapping=CliMapping(
        command="export",
        help="Export a Documa IR document.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument("format", ("--format",), options={"default": "json"}),
            CliArgument("out", ("--out",), "Output file path."),
            CliArgument(
                "max_chars",
                ("--max-chars",),
                "Target max characters per generated chunk.",
                options={"default": 1200},
            ),
        ),
        before="block-demo",
        order=3,
    ),
)


PROCESS = ToolSpec(
    name="documa_process",
    title="Parse and process document",
    description=(
        "Process a large PDF or long document. Pass the required source field (not input_path) "
        "and set out for large files so the full IR is written to disk instead of returned inline. "
        "The response includes a one-line-per-stage pipeline summary; full stage diagnostics are "
        "written to pipeline_report_path when out is set. "
        "source accepts HTTP(S) PDF and Drive links. For connector files, resolve file_uri "
        "to workspace_path or HTTP(S) download URL and retain the canonical Drive URL in source_url."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "description": "Local path, HTTP(S) PDF download, or Google Drive PDF link.",
            },
            "source_url": {
                "type": ["string", "null"],
                "description": "Canonical URL for a materialized PDF or temporary HTTP(S) download.",
            },
            "out": {"type": ["string", "null"]},
            "lang": {"type": "string", "default": "auto"},
            "max_chars": {"type": "integer", "minimum": 1, "default": 1200},
            "export_formats": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["json", "markdown", "rag-json", "block-json"],
                },
            },
            "ocr": {"type": "boolean", "default": False},
            "pdf_provider": {
                "type": "string",
                "enum": ["auto", "rust", "pymupdf"],
                "default": "auto",
            },
            "office_provider": {
                "type": "string",
                "enum": ["auto", "rust", "python"],
                "default": "auto",
            },
            "keyword_provider": {
                "type": "string",
                "enum": ["lingxi", "ngram"],
                "default": "lingxi",
            },
        },
        "required": ["source"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_id": {"type": "string"},
            "output_path": {"type": ["string", "null"]},
            "export_paths": {"type": "object"},
            "pipeline": {"type": "object"},
            "pipeline_report_path": {"type": ["string", "null"]},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="process_document_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_parameters=(
        "source",
        "out",
        "lang",
        "max_chars",
        "export_formats",
        "pdf_provider",
        "office_provider",
        "keyword_provider",
        "source_url",
        "ocr",
    ),
    mcp_annotations=(("export_formats", list[str] | None),),
    mcp_order=1,
    mcp_description=(
        "Parse and process a document.\n"
        "\n"
        "        Required input field: source (not input_path). For large documents,\n"
        "        set out so the full IR is written to disk instead of returned inline.\n"
        "        The response carries a one-line-per-stage pipeline summary; full stage\n"
        "        diagnostics are written to pipeline_report_path when out is set.\n"
        "        source also accepts HTTP(S) PDF URLs and Google Drive PDF links. For\n"
        "        connector files, pass workspace_path or HTTP(S) download URL as source and\n"
        "        canonical Drive URL as source_url; opaque file_uri needs host resolution.\n"
        "        For scanned/image-only PDFs, set ocr=true to extract readable text.\n"
        "        "
    ),
    cli_mapping=CliMapping(
        command="process",
        help="Parse and run the default Documa pipeline.",
        arguments=(
            CliArgument(
                "source",
                help="Local document path, HTTP(S) PDF URL, or Google Drive PDF link.",
            ),
            CliArgument(
                "source_url",
                ("--source-url",),
                "Canonical source URL for a materialized PDF or temporary download URL.",
            ),
            CliArgument("out", ("--out",), "Output directory."),
            CliArgument("lang", ("--lang",), "Comma-separated language hints."),
            CliArgument(
                "max_chars",
                ("--max-chars",),
                "Target max characters per generated chunk.",
            ),
            CliArgument(
                "ocr",
                ("--ocr",),
                "Run OCR on image-only pages and embedded images (requires documa[all]).",
                options={"action": "store_true"},
            ),
            CliArgument("pdf_provider", ("--pdf-provider",)),
            CliArgument("office_provider", ("--office-provider",)),
            CliArgument("keyword_provider", ("--keyword-provider",)),
            CliArgument(
                "export_formats",
                ("--export-format",),
                "Additional export format to write when --out is provided. Can be repeated.",
                options={
                    "action": "append",
                    "choices": ["json", "markdown", "rag-json", "block-json"],
                },
            ),
        ),
        before="block-demo",
        order=1,
    ),
)


INGEST_MAILBOX = ToolSpec(
    name="documa_ingest_mailbox",
    title="Ingest email mailbox directory",
    description=(
        "Ingest a directory of .eml/.msg messages as a Documa email collection, "
        "writing one processed document per message plus a mailbox manifest."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "source": {"type": "string"},
            "out": {"type": "string"},
            "lang": {"type": "string", "default": "auto"},
            "max_chars": {"type": "integer", "minimum": 1, "default": 1200},
            "export_formats": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["json", "markdown", "rag-json", "block-json"],
                },
            },
            "recursive": {"type": "boolean", "default": False},
            "continue_on_error": {"type": "boolean", "default": True},
            "progress": {
                "type": "string",
                "enum": ["text", "jsonl"],
                "default": "text",
            },
        },
        "required": ["source", "out"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "collection_type": {"type": "string"},
            "manifest_path": {"type": "string"},
            "summary": {"type": "object"},
            "documents": {"type": "array"},
            "errors": {"type": "array"},
        },
        "required": ["status", "summary"],
    },
    annotations={"readOnlyHint": False},
    handler_name="ingest_mailbox_tool",
    profiles=frozenset({"admin"}),
    mcp_annotations=(("export_formats", list[str] | None),),
    mcp_order=2,
    mcp_description="Ingest a directory of EML/MSG messages as a Documa email collection.",
    cli_mapping=CliMapping(
        command="ingest-mailbox",
        help="Ingest a directory of .eml/.msg messages.",
        arguments=(
            CliArgument(
                "source", help="Path to a directory containing email messages."
            ),
            CliArgument(
                "out",
                ("--out",),
                "Output directory for the mailbox manifest and message IRs.",
            ),
            CliArgument("lang", ("--lang",), "Comma-separated language hints."),
            CliArgument(
                "max_chars",
                ("--max-chars",),
                "Target max characters per generated chunk.",
            ),
            CliArgument(
                "export_formats",
                ("--export-format",),
                "Export format for each message. Defaults to rag-json and block-json. Can be repeated.",
                options={
                    "action": "append",
                    "choices": ["json", "markdown", "rag-json", "block-json"],
                },
            ),
            CliArgument(
                "recursive",
                ("--recursive",),
                "Recursively scan nested folders.",
                options={"action": "store_true"},
            ),
            CliArgument(
                "fail_fast",
                ("--fail-fast",),
                "Stop after the first message that fails to parse or process.",
                options={"action": "store_true", "default": False},
                parameter="continue_on_error",
                invert=True,
            ),
            CliArgument("progress", ("--progress",)),
        ),
        before="block-demo",
        order=2,
        success_statuses=("ok", "partial"),
    ),
)


INSPECT = ToolSpec(
    name="documa_inspect",
    title="Inspect Documa IR",
    description="Return a structured summary of pages, chunks, relations, tables, and images.",
    input_schema={
        "type": "object",
        "properties": {"ir_path": {"type": "string"}},
        "required": ["ir_path"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_id": {"type": "string"},
            "page_count": {"type": "integer"},
            "chunk_count": {"type": "integer"},
            "relation_count": {"type": "integer"},
        },
        "required": ["status", "document_id"],
    },
    annotations={"readOnlyHint": True},
    handler_name="inspect_document_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=4,
    mcp_description="Inspect a Documa IR file.",
    cli_mapping=CliMapping(
        command="inspect",
        help="Inspect a Documa IR document.",
        arguments=(CliArgument("ir_path", help="Path to documa.ir.json."),),
        before="block-demo",
        order=4,
    ),
)


SUMMARIZE = ToolSpec(
    name="documa_summarize",
    title="Create a local extractive document summary",
    description=(
        "Select exact source clauses with Rust LingXi TextRank without invoking an LLM. "
        "Each clause retains block and page evidence; top_k is a soft limit because LingXi may "
        "preserve structured or numeric facts beyond it."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "scope_block_id": {"type": ["string", "null"]},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 100, "default": 8},
            "provider": {"type": "string", "enum": ["lingxi"], "default": "lingxi"},
            "similarity": {
                "type": "string",
                "enum": ["bm25", "lexical"],
                "default": "bm25",
            },
            "min_explainability": {
                "type": ["number", "null"],
                "minimum": 0,
                "maximum": 1,
                "default": 0.35,
            },
            "redundancy_threshold": {
                "type": ["number", "null"],
                "minimum": 0,
                "maximum": 1,
                "default": 0.8,
            },
            "min_sentence_chars": {"type": "integer", "minimum": 1, "default": 8},
            "max_window_chars": {
                "type": "integer",
                "minimum": 1000,
                "maximum": 200000,
                "default": 40000,
            },
            "text_form": {
                "type": "string",
                "enum": ["raw", "normalized"],
                "default": "normalized",
                "description": "Select the preserved raw source text or Documa's separately stored normalized text.",
            },
        },
        "required": ["ir_path"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_id": {"type": "string"},
            "summary": {"type": "string"},
            "sentences": {"type": "array"},
            "provider": {"type": "string"},
            "provider_version": {"type": "string"},
            "uses_llm": {"type": "boolean"},
            "llm_tokens_used": {"type": "integer"},
            "text_form": {"type": "string"},
            "offset_space": {"type": "string"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="summarize_document_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=5,
    mcp_description="Select source-linked clauses locally with Rust LingXi; no LLM is invoked.",
    cli_mapping=CliMapping(
        command="summarize",
        help="Create a source-linked extractive summary locally with Rust LingXi.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument(
                "scope_block_id",
                ("--scope-block-id",),
                "Restrict the summary to one block subtree.",
            ),
            CliArgument(
                "top_k", ("--top-k",), "Soft limit for ordinary selected clauses."
            ),
            CliArgument("provider", ("--provider",)),
            CliArgument("similarity", ("--similarity",)),
            CliArgument("min_explainability", ("--min-explainability",)),
            CliArgument("redundancy_threshold", ("--redundancy-threshold",)),
            CliArgument("min_sentence_chars", ("--min-sentence-chars",)),
            CliArgument("max_window_chars", ("--max-window-chars",)),
            CliArgument("text_form", ("--text-form",)),
        ),
        before="block-demo",
        order=5,
    ),
)


VIEW = ToolSpec(
    name="documa_view",
    title="Build Documa universal viewer",
    description=(
        "Build a hierarchical human-viewer payload for any Documa-supported source or existing IR, "
        "including document metadata, block metadata, optional body text, and query matches."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "source": {"type": ["string", "null"]},
            "ir_path": {"type": ["string", "null"]},
            "out": {"type": ["string", "null"]},
            "format": {
                "type": "string",
                "enum": ["json", "markdown", "html"],
                "default": "json",
            },
            "query": {"type": "string", "default": ""},
            "lang": {"type": "string", "default": "auto"},
            "max_chars": {"type": "integer", "minimum": 1, "default": 1200},
            "max_depth": {"type": ["integer", "null"], "minimum": 0},
            "include_body": {"type": "boolean", "default": False},
            "body_chars": {"type": "integer", "minimum": 1, "default": 1200},
            "result_limit": {"type": "integer", "minimum": 0, "default": 10},
            "pdf_provider": {
                "type": "string",
                "enum": ["auto", "rust", "pymupdf"],
                "default": "auto",
            },
            "office_provider": {
                "type": "string",
                "enum": ["auto", "rust", "python"],
                "default": "auto",
            },
            "keyword_provider": {
                "type": "string",
                "enum": ["lingxi", "ngram"],
                "default": "lingxi",
            },
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_id": {"type": "string"},
            "format": {"type": "string"},
            "output_path": {"type": ["string", "null"]},
            "viewer": {"type": ["object", "null"]},
            "content": {"type": ["string", "null"]},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="view_document_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=6,
    mcp_description="Build a universal hierarchical human viewer for any Documa-supported document.",
    cli_mapping=CliMapping(
        command="view",
        help="Build a universal human viewer for any Documa-supported document.",
        arguments=(
            CliArgument(
                "target",
                help="Source document path, or documa.ir.json when --from-ir is set.",
                bind=False,
            ),
            CliArgument(
                "from_ir",
                ("--from-ir",),
                "Read target as an existing Documa IR JSON file.",
                options={"action": "store_true"},
                bind=False,
            ),
            CliArgument("out", ("--out",), "Output file path."),
            CliArgument("format", ("--format",)),
            CliArgument(
                "query",
                ("--query",),
                "Optional lexical query to highlight matching blocks.",
            ),
            CliArgument(
                "lang",
                ("--lang",),
                "Comma-separated language hints when target is a source document.",
            ),
            CliArgument(
                "max_chars",
                ("--max-chars",),
                "Target max characters per generated chunk.",
            ),
            CliArgument(
                "max_depth", ("--max-depth",), "Maximum hierarchy depth to include."
            ),
            CliArgument(
                "include_body",
                ("--include-body",),
                "Include bounded block body text in the viewer payload.",
                options={"action": "store_true"},
            ),
            CliArgument(
                "body_chars",
                ("--body-chars",),
                "Maximum body characters per block when included.",
            ),
            CliArgument(
                "result_limit", ("--result-limit",), "Maximum query result count."
            ),
            CliArgument("pdf_provider", ("--pdf-provider",)),
            CliArgument("office_provider", ("--office-provider",)),
            CliArgument("keyword_provider", ("--keyword-provider",)),
        ),
        before="block-demo",
        order=6,
        custom_dispatch=True,
    ),
)


LIST_BLOCKS = ToolSpec(
    name="documa_list_blocks",
    title="List Documa document blocks",
    description="Return a progressive-disclosure block list without full block bodies.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "depth": {"type": ["integer", "null"], "minimum": 0},
            "parent_id": {"type": ["string", "null"]},
            "include_metadata_summary": {"type": "boolean", "default": True},
            "limit": {
                "type": ["integer", "null"],
                "minimum": 1,
                "description": "Return at most this many blocks; pair with offset to page through large documents.",
            },
            "offset": {"type": "integer", "minimum": 0, "default": 0},
        },
        "required": ["ir_path"],
    },
    output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
    annotations={"readOnlyHint": True},
    handler_name="list_blocks_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=7,
    mcp_description="List progressive document blocks without full block bodies.",
    cli_mapping=CliMapping(
        command="blocks",
        help="List Documa document blocks.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument("depth", ("--depth",), "Maximum block depth to return."),
            CliArgument(
                "parent_id",
                ("--parent-id",),
                "Only return direct children of this block id.",
            ),
            CliArgument(
                "no_metadata_summary",
                ("--no-metadata-summary",),
                "Omit keyword metadata summaries.",
                options={"action": "store_true", "default": False},
                parameter="include_metadata_summary",
                invert=True,
            ),
            CliArgument("limit", ("--limit",), "Maximum blocks to return (paging)."),
            CliArgument("offset", ("--offset",), "Skip this many blocks (paging)."),
        ),
        before="block-demo",
        order=7,
    ),
)


_BLOCK_REFERENCE_ARGUMENTS = (
    CliArgument("ir_path", help="Path to documa.ir.json or a registry document id."),
    CliArgument("block_id", ("--id",), "Document block id."),
    CliArgument("store_dir", ("--store-dir",), "Registry directory for document ids."),
)


INSPECT_BLOCK = ToolSpec(
    name="documa_inspect_block",
    title="Inspect Documa document block metadata",
    description="Return metadata for a single document block without expanding all body text.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "block_id": {"type": "string"},
            "store_dir": {"type": "string", "default": ".documa"},
        },
        "required": ["ir_path", "block_id"],
    },
    output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
    annotations={"readOnlyHint": True},
    handler_name="inspect_block_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=8,
    mcp_description="Inspect metadata for one progressive document block.",
    cli_mapping=CliMapping(
        command="block",
        help="Inspect or read a Documa document block.",
        arguments=_BLOCK_REFERENCE_ARGUMENTS,
        custom_dispatch=True,
        register=False,
    ),
)


READ_BLOCK = ToolSpec(
    name="documa_read_block",
    title="Read Documa document block body",
    description="Read exact source text for a selected Documa block after evidence search, optionally including descendants.",
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "ir_path": {"type": "string"},
            "store_dir": {"type": ["string", "null"]},
            "include_evidence_receipt": _INCLUDE_EVIDENCE_RECEIPT,
            "block_id": {"type": "string"},
            "include_children": {"type": "boolean", "default": False},
            "max_chars": {"type": ["integer", "null"], "minimum": 1},
            "max_tokens": {
                "type": ["integer", "null"],
                "minimum": 1,
                "description": "Truncate content to this many tokens, counted by the configured token counter (tiktoken auto-detected, or DOCUMA_TOKEN_COUNTER=anthropic:<model>); errors with TOKEN_COUNTER_UNAVAILABLE when no counter is configured. The tighter of max_chars/max_tokens wins.",
            },
            "start": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "Continuation character cursor returned by a previous read.",
            },
        },
        "required": ["ir_path", "block_id"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA,
        },
    },
    annotations={"readOnlyHint": True},
    handler_name="read_block_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=9,
    mcp_description="Read one selected document block body.",
    cli_mapping=CliMapping(
        command="block",
        help="Inspect or read a Documa document block.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            *_BLOCK_REFERENCE_ARGUMENTS,
            CliArgument(
                "read",
                ("--read",),
                "Read block body instead of metadata.",
                options={"action": "store_true"},
                bind=False,
            ),
            CliArgument(
                "include_children",
                ("--include-children",),
                "Include descendant block bodies when reading.",
                options={"action": "store_true"},
            ),
            CliArgument("max_chars", ("--max-chars",), "Limit returned body text."),
            CliArgument(
                "max_tokens",
                ("--max-tokens",),
                "Limit returned body to an estimated token budget (CJK-aware).",
            ),
            CliArgument("start", ("--start",), "Continuation character cursor."),
            _EVIDENCE_RECEIPT_FLAG,
        ),
        before="block-demo",
        order=8,
        custom_dispatch=True,
    ),
)


READ_BLOCKS = ToolSpec(
    name="documa_read_blocks",
    title="Read several Documa evidence blocks",
    description="Batch-read selected blocks under one exact token budget, with optional deterministic context expansion.",
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "ir_path": {"type": "string"},
            "store_dir": {"type": ["string", "null"]},
            "include_evidence_receipt": _INCLUDE_EVIDENCE_RECEIPT,
            "block_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
            "total_max_tokens": {"type": "integer", "minimum": 1, "default": 800},
            "per_block_max_tokens": {"type": ["integer", "null"], "minimum": 1},
            "context_mode": {
                "type": "string",
                "enum": ["none", "auto", "neighbors", "children", "related"],
                "default": "none",
                "description": "related reads requested blocks first, then up to two caption-linked blocks or adjacent siblings per requested block.",
            },
        },
        "required": ["ir_path", "block_ids"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA,
            "results": _EVIDENCE_ITEMS,
            "budget": {"type": "object"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="read_blocks_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_annotations=(("block_ids", list[str]),),
    typed_schema_fields=("context_mode",),
    mcp_order=10,
    mcp_description="Batch-read evidence blocks under one exact shared token budget.",
    cli_mapping=CliMapping(
        command="read-blocks",
        help="Batch-read evidence blocks under one token budget.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("ir_path", help="Path to documa.ir.json or a registry document id."),
            CliArgument("store_dir", ("--store-dir",), "Registry directory for document ids."),
            CliArgument(
                "block_ids",
                ("--id",),
                "Block id; repeatable.",
                options={"action": "append"},
            ),
            CliArgument("total_max_tokens", ("--total-max-tokens",)),
            CliArgument("per_block_max_tokens", ("--per-block-max-tokens",)),
            CliArgument("context_mode", ("--context-mode",)),
            _EVIDENCE_RECEIPT_FLAG,
        ),
        before="block-demo",
        order=9,
    ),
)


_SEARCH_METADATA_FILTERS = {
    "type": ["object", "null"],
    "additionalProperties": False,
    "description": "Intersect metadata conditions before ranking. Arrays match any specified value. Null fields are omitted.",
    "properties": {
        "page": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "minProperties": 1,
            "properties": {
                "min": {"type": ["integer", "null"], "minimum": 1},
                "max": {"type": ["integer", "null"], "minimum": 1},
            },
        },
        "block_type": {
            "type": ["array", "null"],
            "minItems": 1,
            "items": {"type": "string", "enum": list(BLOCK_TYPES)},
        },
        "doc_region": {
            "type": ["array", "null"],
            "minItems": 1,
            "items": {"type": "string", "enum": list(DOC_REGIONS)},
        },
        "min_confidence": {"type": ["number", "null"], "minimum": 0, "maximum": 1},
        "language": {
            "type": ["array", "null"],
            "minItems": 1,
            "items": {"type": "string"},
        },
        "ocr": {"type": ["boolean", "null"]},
    },
}
_SEARCH_CURSOR = {
    "type": ["string", "null"],
    "description": "Resume a filtered search with its previous next_cursor.",
}
_METADATA_FILTERS_ARGUMENT = CliArgument(
    "filters_json",
    ("--filters-json",),
    "Apply a JSON object of metadata conditions.",
    parameter="filters",
    decode_json=True,
)
_SEARCH_CURSOR_ARGUMENT = CliArgument(
    "cursor", ("--cursor",), "Resume a filtered search page."
)


SEARCH_BLOCKS = ToolSpec(
    name="documa_search_blocks",
    title="Search Documa document blocks",
    description="Search large PDF or long-document evidence blocks by metadata, keywords, previews, and bounded body snippets before reading full text. Low-coverage or non-body top hits return refinement hints instead of an automatic read action.",
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "filters": _SEARCH_METADATA_FILTERS,
            "cursor": _SEARCH_CURSOR,
            "ir_path": {"type": "string"},
            "query": {
                "type": "string",
                "default": "",
                "description": "Lexical query. Prefer 2-4 discriminative literals or quoted phrases; avoid broad natural-language filler.",
            },
            "limit": {"type": "integer", "minimum": 1, "default": 10},
            "offset": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "Skip this many ranked results; use with total_matches for paging.",
            },
            "any_of": {
                "type": ["array", "null"],
                "items": {"type": "string"},
                "description": "Optional non-duplicative synonyms or alternate spellings that expand recall; do not repeat query terms.",
            },
            "fields": {"type": ["array", "null"], "items": {"type": "string"}},
            "snippet_fields": {"type": ["array", "null"], "items": {"type": "string"}},
            "response_profile": {
                "type": "string",
                "enum": ["nav", "evidence", "debug"],
                "default": "nav",
                "description": "nav returns only routing fields; evidence adds citation and selection metadata; debug adds diagnostics.",
            },
            "verbosity": {
                "type": "string",
                "enum": ["compact", "standard", "debug"],
                "description": "Deprecated compatibility alias. Explicit compact/standard requests the legacy evidence shape; debug maps to response_profile=debug.",
            },
            "include_snippets": {"type": "boolean", "default": True},
            "max_snippets_per_block": {"type": "integer", "minimum": 0, "default": 2},
            "search_body": {"type": "boolean", "default": True},
            "context_chars": {"type": "integer", "minimum": 0, "default": 24},
            "context_words": {"type": "integer", "minimum": 0, "default": 8},
            "max_response_tokens": {
                "type": ["integer", "null"],
                "minimum": 0,
                "description": "Hard ceiling on the complete compact-serialized structured response. Default: an automatic 2000-token ceiling when a token counter is configured; pass 0 to disable.",
            },
            "granularity": {
                "type": "string",
                "enum": ["auto", "section", "leaf", "mixed"],
                "default": "auto",
            },
            "scope_block_id": {
                "type": ["string", "null"],
                "description": "Restrict retrieval to this block and its descendants.",
            },
            "max_evidence_tokens": {
                "type": ["integer", "null"],
                "minimum": 1,
                "description": "Exact shared token cap used by adaptive evidence selection.",
            },
            "adaptive_top_k": {"type": "boolean", "default": True},
            "max_results_per_branch": {"type": ["integer", "null"], "minimum": 1},
        },
        "required": ["ir_path", "query"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "next_cursor": {"type": "string"},
            "has_more": {"type": "boolean"},
        },
    },
    annotations={"readOnlyHint": True},
    handler_name="search_blocks_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=11,
    typed_schema_fields=("filters",),
    mcp_description="Search progressive document blocks with bounded snippets.",
    cli_mapping=CliMapping(
        command="search-blocks",
        help="Search Documa document blocks.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument(
                "query", ("--query",), "Lexical query.", options={"default": None}
            ),
            CliArgument("limit", ("--limit",), "Maximum result count."),
            CliArgument(
                "offset", ("--offset",), "Skip this many ranked results (paging)."
            ),
            CliArgument(
                "any_of",
                ("--term",),
                "Additional OR search term.",
                options={"action": "append"},
            ),
            CliArgument(
                "fields",
                ("--field",),
                "Restrict searched fields. Repeatable.",
                options={"action": "append"},
            ),
            CliArgument(
                "snippet_fields",
                ("--snippet-field",),
                "Field allowed to produce snippets. Repeatable.",
                options={"action": "append"},
            ),
            CliArgument(
                "response_profile",
                ("--response-profile",),
                "Search response profile; nav is the smallest routing-only shape.",
            ),
            CliArgument(
                "verbosity", ("--verbosity",), "Deprecated legacy result detail alias."
            ),
            CliArgument(
                "no_snippets",
                ("--no-snippets",),
                "Return matches without snippet context.",
                options={"action": "store_true", "default": False},
                parameter="include_snippets",
                invert=True,
            ),
            CliArgument(
                "no_body",
                ("--no-body",),
                "Do not search full block body text.",
                options={"action": "store_true", "default": False},
                parameter="search_body",
                invert=True,
            ),
            CliArgument(
                "max_snippets_per_block",
                ("--max-snippets-per-block",),
                "Maximum snippets per result block.",
            ),
            CliArgument(
                "context_chars",
                ("--context-chars",),
                "CJK characters around snippet matches.",
            ),
            CliArgument(
                "context_words",
                ("--context-words",),
                "ASCII words around snippet matches.",
            ),
            CliArgument(
                "max_response_tokens",
                ("--max-response-tokens",),
                "Hard ceiling on estimated response tokens; lowest-ranked rows drop first.",
            ),
            CliArgument("granularity", ("--granularity",)),
            CliArgument("scope_block_id", ("--scope-block-id",)),
            CliArgument("max_evidence_tokens", ("--max-evidence-tokens",)),
            CliArgument(
                "no_adaptive_top_k",
                ("--no-adaptive-top-k",),
                options={"action": "store_true", "default": False},
                parameter="adaptive_top_k",
                invert=True,
            ),
            CliArgument("max_results_per_branch", ("--max-results-per-branch",)),
            _METADATA_FILTERS_ARGUMENT,
            _SEARCH_CURSOR_ARGUMENT,
        ),
        before="block-demo",
        order=10,
    ),
)


BLOCK_TREE = ToolSpec(
    name="documa_block_tree",
    title="Return Documa document block tree",
    description="Return the block hierarchy (the document outline) without expanding block bodies. Use max_depth=2-3 for a cheap structural overview.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
            "max_depth": {
                "type": ["integer", "null"],
                "minimum": 0,
                "description": "Collapse subtrees below this depth to children_count.",
            },
            "max_nodes": {"type": "integer", "minimum": 1, "default": 500},
            "include_citations": {
                "type": "boolean",
                "default": False,
                "description": "Set true to add per-node page citation labels; the default lean outline omits them.",
            },
            "include_sketches": {
                "type": "boolean",
                "default": False,
                "description": "Set true to attach a precomputed one-glance summary (sketch) and read_cost_chars per section from the search sidecar; the cheapest document overview.",
            },
        },
        "required": ["ir_path"],
    },
    output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
    annotations={"readOnlyHint": True},
    handler_name="block_tree_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=15,
    mcp_description=(
        "Return the progressive document block hierarchy (the document outline).\n"
        "\n"
        "        include_sketches=true attaches a precomputed one-glance summary and\n"
        "        read cost per section — the cheapest way to get a document overview.\n"
        "        "
    ),
    cli_mapping=CliMapping(
        command="block-tree",
        help="Return the Documa document block tree (outline).",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument(
                "max_depth",
                ("--max-depth",),
                "Collapse subtrees below this depth to children_count.",
            ),
            CliArgument(
                "max_nodes",
                ("--max-nodes",),
                "Maximum nodes emitted before truncation.",
            ),
            CliArgument(
                "citations",
                ("--citations",),
                "Add per-node page citation labels (omitted by default).",
                options={"action": "store_true"},
                parameter="include_citations",
            ),
            CliArgument(
                "no_citations",
                ("--no-citations",),
                SUPPRESS,
                options={"action": "store_true"},
                bind=False,
            ),
            CliArgument(
                "include_sketches",
                ("--include-sketches",),
                "Attach precomputed per-section sketches and read costs from the search sidecar.",
                options={"action": "store_true"},
            ),
        ),
        before="block-demo",
        order=13,
    ),
)


BLOCK_XREF = ToolSpec(
    name="documa_block_xref",
    title="Return Documa block references",
    description="Return parent, children, source blocks, source chunks, and relations for one block.",
    input_schema={
        "type": "object",
        "properties": {"ir_path": {"type": "string"}, "block_id": {"type": "string"}},
        "required": ["ir_path", "block_id"],
    },
    output_schema={"type": "object", "properties": {"status": {"type": "string"}}},
    annotations={"readOnlyHint": True},
    handler_name="block_xref_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=16,
    mcp_description="Return references around one progressive document block.",
    cli_mapping=CliMapping(
        command="block-xref",
        help="Return parent, children, source, and relation refs.",
        arguments=(
            CliArgument("ir_path", help="Path to documa.ir.json."),
            CliArgument("block_id", ("--id",), "Document block id."),
        ),
        before="block-demo",
        order=14,
    ),
)


BENCHMARK = ToolSpec(
    name="documa_benchmark",
    title="Run Documa fixture benchmark",
    description="Validate the fixture manifest and report benchmark readiness for Documa parsing risks.",
    input_schema={
        "type": "object",
        "properties": {
            "manifest_path": {
                "type": "string",
                "default": "fixtures/pdf/manifest.json",
            },
            "fixtures_dir": {"type": "string", "default": "fixtures/pdf"},
            "out": {"type": ["string", "null"]},
            "require_files": {"type": "boolean", "default": False},
            "mode": {
                "type": "string",
                "enum": ["readiness", "quality"],
                "default": "readiness",
            },
            "gold_dir": {"type": "string", "default": "fixtures/pdf/gold"},
            "quality_threshold": {"type": "number", "default": 0.85},
            "pdf_provider": {
                "type": "string",
                "enum": ["auto", "rust", "pymupdf"],
                "default": "auto",
            },
            "keyword_provider": {
                "type": "string",
                "enum": ["lingxi", "ngram"],
                "default": "lingxi",
            },
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "summary": {"type": "object"},
            "cases": {"type": "array"},
            "output_path": {"type": ["string", "null"]},
        },
        "required": ["status", "summary", "cases"],
    },
    annotations={"readOnlyHint": True},
    handler_name="benchmark_tool",
    profiles=frozenset({"admin"}),
    mcp_order=34,
    mcp_description="Run the Documa fixture benchmark.",
    cli_mapping=CliMapping(
        command="benchmark",
        help="Run Documa benchmark fixtures.",
        arguments=(
            CliArgument(
                "manifest",
                ("--manifest",),
                "Path to fixture manifest JSON.",
                parameter="manifest_path",
            ),
            CliArgument(
                "fixtures_dir",
                ("--fixtures-dir",),
                "Directory containing fixture files.",
            ),
            CliArgument("out", ("--out",), "Output JSON file path."),
            CliArgument(
                "require_files",
                ("--require-files",),
                "Fail cases with missing fixture files.",
                options={"action": "store_true"},
            ),
            CliArgument(
                "mode",
                ("--mode",),
                "readiness checks files; quality scores against gold annotations.",
            ),
            CliArgument(
                "gold_dir",
                ("--gold-dir",),
                "Directory holding gold expected.partial.json files.",
            ),
            CliArgument(
                "quality_threshold",
                ("--quality-threshold",),
                "Minimum score for a quality case to pass.",
            ),
            CliArgument("pdf_provider", ("--pdf-provider",)),
            CliArgument("keyword_provider", ("--keyword-provider",)),
        ),
        before="diff",
        order=2,
    ),
)


DOCTOR = ToolSpec(
    name="documa_doctor",
    title="Run Documa environment diagnostics",
    description="Check package, optional dependency, and fixture readiness for Documa.",
    input_schema={
        "type": "object",
        "properties": {
            "project_root": {"type": "string", "default": "."},
            "include_benchmark": {"type": "boolean", "default": True},
            "store_dir": {"type": ["string", "null"], "default": None},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "documa_version": {"type": "string"},
            "summary": {"type": "object"},
            "checks": {"type": "array"},
        },
        "required": ["status", "summary", "checks"],
    },
    annotations={"readOnlyHint": True},
    handler_name="doctor_tool",
    profiles=frozenset({"admin"}),
    mcp_order=35,
    mcp_description="Run Documa environment diagnostics.",
    cli_mapping=CliMapping(
        command="doctor",
        help="Run Documa environment diagnostics.",
        arguments=(
            CliArgument(
                "project_root",
                ("--project-root",),
                "Project root for local readiness checks.",
            ),
            CliArgument(
                "no_benchmark",
                ("--no-benchmark",),
                "Skip fixture benchmark readiness checks.",
                options={"action": "store_true", "default": False},
                parameter="include_benchmark",
                invert=True,
            ),
            CliArgument(
                "store_dir",
                ("--store-dir",),
                "Also report document store health for this directory.",
            ),
        ),
        order=1,
        success_statuses=("ok", "warning"),
    ),
)


INGEST = ToolSpec(
    name="documa_ingest",
    title="Ingest document into the local store",
    description=(
        "Parse + process a document into the local document store and return a stable, "
        "content-addressed document_id. Re-ingesting identical content deduplicates."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "source": {"type": "string"},
            "store_dir": {"type": ["string", "null"]},
            "lang": {"type": "string", "default": "auto"},
            "max_chars": {"type": "integer", "minimum": 1, "default": 1200},
            "ocr": {"type": "boolean", "default": False},
            "pdf_provider": {
                "type": "string",
                "enum": ["auto", "rust", "pymupdf"],
                "default": "auto",
            },
            "office_provider": {
                "type": "string",
                "enum": ["auto", "rust", "python"],
                "default": "auto",
            },
            "keyword_provider": {
                "type": "string",
                "enum": ["lingxi", "ngram"],
                "default": "lingxi",
            },
        },
        "required": ["source"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_id": {"type": "string"},
            "deduplicated": {"type": "boolean"},
            "ir_path": {"type": "string"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="ingest_document_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=12,
    mcp_description=(
        "Ingest a document into the local store; returns a stable doc- registry id and keeps the collection index fresh."
    ),
    cli_mapping=CliMapping(
        command="ingest",
        help="Ingest a document into the local store; returns a stable document_id.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument(
                "source", help="Path to the source document.", options={"nargs": "?"}
            ),
            CliArgument("store_dir", ("--store-dir",), "Document store directory."),
            CliArgument("lang", ("--lang",), "Comma-separated language hints."),
            CliArgument(
                "max_chars",
                ("--max-chars",),
                "Target max characters per generated chunk.",
            ),
            CliArgument(
                "ocr",
                ("--ocr",),
                "Run OCR on image-only pages and embedded images (requires documa[all]).",
                options={"action": "store_true"},
            ),
            CliArgument(
                "rebuild_index",
                ("--rebuild-index",),
                "Rebuild registry.json from stored documents.",
                options={"action": "store_true"},
                bind=False,
            ),
            CliArgument(
                "no_update_index",
                ("--no-update-index",),
                "Skip the incremental collection index update after ingest.",
                options={"action": "store_true"},
                parameter="update_index",
                invert=True,
            ),
            CliArgument("pdf_provider", ("--pdf-provider",)),
            CliArgument("office_provider", ("--office-provider",)),
            CliArgument("keyword_provider", ("--keyword-provider",)),
        ),
        before="delete-document",
        order=1,
        custom_dispatch=True,
    ),
)


LIST_DOCUMENTS = ToolSpec(
    name="documa_list_documents",
    title="List ingested documents",
    description="List all documents registered in the local document store.",
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "store_dir": {"type": ["string", "null"]},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_count": {"type": "integer"},
            "documents": {"type": "array"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="list_documents_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=21,
    mcp_description="List registry documents so collection read_refs can be resolved.",
    cli_mapping=CliMapping(
        command="list-documents",
        help="List documents in the local store.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("store_dir", ("--store-dir",), "Document store directory."),
        ),
        before="delete-document",
        order=2,
    ),
)


INSPECT_STORE = ToolSpec(
    name="documa_inspect_store",
    title="Inspect local document store health",
    description=(
        "Report store health: index integrity, entries with missing IR files, orphan "
        "document directories, and registry lock state."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "store_dir": {"type": ["string", "null"]},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "document_count": {"type": "integer"},
            "missing_ir": {"type": "array"},
            "orphan_dirs": {"type": "array"},
            "lock": {"type": "object"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="inspect_store_tool",
    profiles=frozenset({"admin"}),
    cli_mapping=CliMapping(
        command="inspect-store",
        help="Report local document store health.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("store_dir", ("--store-dir",), "Document store directory."),
        ),
        order=2,
        success_statuses=("ok", "warning"),
    ),
)


PACK_COLLECTION = ToolSpec(
    name="documa_pack_collection",
    title="Pack a Collection into one file",
    description="Import a legacy directory Collection into a new, verified SQLite file.",
    input_schema={"type": "object", "properties": {
        "source_store_dir": {"type": "string"},
        "output": {"type": "string"},
        "collection_id": {"type": "string", "default": "default"},
        "source_root": {"type": "string"},
    }, "required": ["source_store_dir", "output"]},
    output_schema={"type": "object", "required": ["status"]},
    annotations={"readOnlyHint": False},
    handler_name="pack_collection_tool",
    profiles=frozenset({"admin"}),
    cli_mapping=CliMapping(
        command="pack-collection",
        help="Pack a legacy Collection into a new file.",
        arguments=(
            CliArgument("source_store_dir", ("--source-store-dir",)),
            CliArgument("output", ("--output",)),
            CliArgument("collection_id", ("--collection-id",)),
            CliArgument("source_root", ("--source-root",), "Optional root for collecting original files."),
        ),
    ),
)


EXPORT_COLLECTION_IR = ToolSpec(
    name="documa_export_collection_ir",
    title="Export an IR document from a packed Collection",
    description="Reassemble the original IR JSON for a document in a packed Collection.",
    input_schema={"type": "object", "properties": {
        "store_path": {"type": "string"},
        "document_id": {"type": "string"},
    }, "required": ["store_path", "document_id"]},
    output_schema={"type": "object", "required": ["status"]},
    annotations={"readOnlyHint": True},
    handler_name="export_collection_ir_tool",
    profiles=frozenset({"admin"}),
    cli_mapping=CliMapping(
        command="export-collection-ir",
        help="Print a complete IR from a packed Collection.",
        arguments=(
            CliArgument("store_path", ("--store-path",)),
            CliArgument("document_id", ("--document-id",)),
        ),
    ),
)


SNAPSHOT_COLLECTION = ToolSpec(
    name="documa_snapshot_collection",
    title="Create a portable Collection snapshot",
    description="Create and validate a transaction-consistent Collection copy at a new path.",
    input_schema={"type": "object", "properties": {
        "store_path": {"type": "string"},
        "output": {"type": "string"},
    }, "required": ["store_path", "output"]},
    output_schema={"type": "object", "required": ["status"]},
    annotations={"readOnlyHint": False},
    handler_name="snapshot_collection_tool",
    profiles=frozenset({"admin"}),
    cli_mapping=CliMapping(
        command="snapshot-collection",
        help="Publish a portable snapshot to a new file.",
        arguments=(
            CliArgument("store_path", ("--store-path",)),
            CliArgument("output", ("--output",)),
        ),
    ),
)


INDEX_COLLECTION = ToolSpec(
    name="documa_index_collection",
    title="Build local collection index",
    description="Build or rebuild the local SQLite FTS collection index from active registry documents.",
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "store_dir": {"type": ["string", "null"]},
            "collection_id": {"type": "string", "default": "default"},
            "build_topics": {
                "type": ["boolean", "null"],
                "description": "Build or disable the optional local topics index. Omit to retain its setting.",
            },
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "collection_id": {"type": "string"},
            "index_path": {"type": "string"},
            "document_count": {"type": "integer"},
            "block_count": {"type": "integer"},
            "index_version": {"type": "string"},
            "topics": {"type": "object"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="index_collection_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=13,
    mcp_description=(
        "Rebuild the local collection search index (repair path; ingest maintains it incrementally)."
    ),
    cli_mapping=CliMapping(
        command="index-collection",
        help="Build the local collection search index.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("store_dir", ("--store-dir",), "Document store directory."),
            CliArgument(
                "collection_id", ("--collection-id",), "Collection identifier."
            ),
            CliArgument("build_topics", ("--build-topics",), options={"action": BooleanOptionalAction, "default": None}),
        ),
        before="block-demo",
        order=11,
    ),
)


_QUERY_GROUPS = {
    "type": ["array", "null"], "minItems": 1, "maxItems": 8,
    "description": "Literal phrase alternatives are OR-ed inside each group. All groups and any query terms must match.",
    "items": {
        "type": "array", "minItems": 1, "maxItems": 8,
        "items": {"type": "string", "minLength": 1, "maxLength": 160},
    },
}
SEARCH_COLLECTION = ToolSpec(
    name="documa_search_collection",
    title="Search local document collection",
    description="Search active large-document registry entries and return citation-ready Documa block results across the local collection index.",
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "filters": _SEARCH_METADATA_FILTERS,
            "cursor": _SEARCH_CURSOR,
            "retriever": {"type": ["string", "null"], "description": "Opt in to a host-approved candidate retriever."},
            "query": {
                "type": "string",
                "default": "",
                "description": "Terms are AND-ed; wrap adjacent words in double quotes for phrase matching.",
            },
            "query_groups": _QUERY_GROUPS,
            "allow_any_term": {
                "type": "boolean",
                "default": True,
                "description": "Allow the lexical any-term fallback (match_mode=any_term) when nothing matches all terms. An explicitly selected retriever still supplies its own candidates.",
            },
            "store_dir": {"type": ["string", "null"]},
            "collection_id": {"type": "string", "default": "default"},
            "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
            "per_document_limit": {"type": ["integer", "null"], "default": None},
            "document_ids": {
                "type": ["array", "null"],
                "items": {"type": "string"},
                "maxItems": 100,
                "description": "Restrict the search to these doc- registry ids (scoped follow-up queries).",
            },
            "group_by_document": {
                "type": "boolean",
                "default": False,
                "description": "Page over document-level rollups (exact hit_count, best snippet, up to 3 read-ready top_blocks) — the right shape for 'which documents mention X'.",
            },
            "response_profile": {
                "type": "string",
                "enum": ["nav", "evidence"],
                "default": "nav",
                "description": "nav emits compact hits/rollups for routing; evidence preserves citation-ready rows.",
            },
            "max_response_tokens": {
                "type": ["integer", "null"],
                "minimum": 0,
                "description": "Hard ceiling on the complete compact-serialized structured response. Default: an automatic 2000-token ceiling when a token counter is configured; pass 0 to disable.",
            },
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "next_cursor": {"type": "string"},
            "retrieval": {"type": "object"},
            "status": {"type": "string"},
            "collection_id": {"type": "string"},
            "query": {"type": "string"},
            "match_mode": {"type": ["string", "null"]},
            "group_by_document": {"type": "boolean"},
            "result_count": {"type": "integer"},
            "document_count": {"type": "integer"},
            "offset": {"type": "integer"},
            "has_more": {"type": "boolean"},
            "results": {"type": "array"},
            "hints": {"type": "array", "items": {"type": "string"}},
            "recommended_next": {"type": "object"},
            "budget": {"type": "object"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="search_collection_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_parameters=(
        "query",
        "store_dir",
        "store_path",
        "collection_id",
        "limit",
        "offset",
        "per_document_limit",
        "document_ids",
        "group_by_document",
        "response_profile",
        "max_response_tokens",
        "filters",
        "cursor",
        "retriever",
        "allow_any_term",
        "query_groups",
    ),
    mcp_order=14,
    typed_schema_fields=("filters", "allow_any_term", "query_groups"),
    mcp_description="Search active registry documents through the local collection index.",
    cli_mapping=CliMapping(
        command="search-collection",
        help="Search all active documents in the local collection index.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("store_dir", ("--store-dir",), "Document store directory."),
            CliArgument(
                "collection_id", ("--collection-id",), "Collection identifier."
            ),
            CliArgument("query", ("--query",), "Lexical query."),
            CliArgument(
                "query_groups", ("--query-groups-json",),
                "JSON array of required groups of literal phrase alternatives.",
                decode_json=True,
            ),
            CliArgument(
                "allow_any_term",
                ("--no-any-term-fallback",),
                "Skip the lexical any-term fallback.",
                options={"action": "store_false"},
            ),
            CliArgument("limit", ("--limit",), "Maximum result count."),
            CliArgument("offset", ("--offset",), "Skip this many results (paging)."),
            CliArgument(
                "per_document_limit",
                ("--per-document-limit",),
                "Maximum results per document.",
            ),
            CliArgument(
                "document_ids",
                ("--document-id",),
                "Restrict to this registry document id. Repeatable.",
                options={"action": "append"},
            ),
            CliArgument(
                "group_by_document",
                ("--group-by-document",),
                "Return document-level rollups instead of a flat block list.",
                options={"action": "store_true"},
            ),
            CliArgument("response_profile", ("--response-profile",)),
            CliArgument(
                "max_response_tokens",
                ("--max-response-tokens",),
                "Hard ceiling on counted response tokens; lowest-ranked rows drop first.",
            ),
            _METADATA_FILTERS_ARGUMENT,
            _SEARCH_CURSOR_ARGUMENT,
            CliArgument("retriever", ("--retriever",), "Use a host-approved candidate retriever."),
        ),
        before="block-demo",
        order=12,
    ),
)


QUERY_PASSAGES = ToolSpec(
    name="documa_query_passages",
    title="Read matching passages from a packed Collection",
    description=(
        "Search body and appendix paragraphs and tables with all terms, then read up to three "
        "blocks (600 tokens each). Continue with next_offset. Check truncated passages before citing. "
        "A normalized scan matches a single literal within each block and can be slow."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string"},
            "query": {"type": "string", "minLength": 1, "maxLength": 512},
            "document_id": {"type": ["string", "null"]},
            "page": {"type": ["integer", "null"], "minimum": 1, "description": "Requires document_id."},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
            "normalized": {"type": "boolean", "default": False},
        },
        "required": ["store_path", "query"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"}, "generation": {"type": "string"},
            "evidence": {"type": "array"}, "next_offset": {"type": ["integer", "null"]},
            "search_ms": {"type": "number"}, "read_ms": {"type": "number"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="query_passages_tool",
    mcp_description="Read up to three passages from a packed Collection. Use page with document_id, then next_offset. Set normalized only to scan for one literal.",
    profiles=_EVIDENCE_PROFILES,
    mcp_order=39,
    cli_mapping=CliMapping(
        command="query-passages",
        help="Search a packed Collection and read matching paragraphs and tables.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("query", ("--query",), "All terms or quoted phrases."),
            CliArgument("document_id", ("--document-id",), "Restrict to one registry document."),
            CliArgument("page", ("--page",), "One-based physical page within --document-id."),
            CliArgument("offset", ("--offset",), "Use next_offset from the previous page of hits."),
            CliArgument("normalized", ("--normalized",), "Scan for one normalized literal.", options={"action": "store_true"}),
        ),
        order=15,
    ),
)


SEARCH_COLLECTION_BATCH = ToolSpec(
    name="documa_search_collection_batch",
    title="Search a collection for multiple questions",
    description=(
        "Search 1–20 questions in input order. Use compact for a shared response budget, "
        "optional verified excerpts and resumable results."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "store_path": {"type": "string", "description": "Path to a packed Collection."},
            "questions": {
                "type": "array", "minItems": 1, "maxItems": 20,
                "items": {
                    "type": "object", "additionalProperties": False,
                    "properties": {
                        "question_id": {"type": "string", "minLength": 1, "maxLength": 80},
                        "query": {"type": "string", "maxLength": 512},
                        "query_groups": _QUERY_GROUPS,
                    },
                    "required": ["question_id"],
                },
            },
            "store_dir": {"type": ["string", "null"]},
            "collection_id": {"type": "string", "default": "default"},
            "limit": {
                "type": ["integer", "null"], "minimum": 1, "maximum": 5,
                "description": "Defaults to 3 in legacy mode and 2 in compact mode.",
            },
            "document_ids": SEARCH_COLLECTION.input_schema["properties"]["document_ids"],
            "response_profile": {"type": "string", "enum": ["legacy", "compact"], "default": "legacy"},
            "route": {"type": ["string", "null"], "description": "Compact route: lexical (default) or topics."},
            "filters": SEARCH_COLLECTION.input_schema["properties"]["filters"],
            "include_evidence": {"type": ["boolean", "null"], "description": "Attach verified excerpts in compact mode."},
            "max_response_tokens": {"type": ["integer", "null"], "minimum": 256, "maximum": 8192},
            "cursor": {"type": ["string", "null"], "description": "Compact continuation for the same query."},
        },
        "required": ["questions"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"}, "items": {"type": "array"},
            "read_refs": {"type": "array"}, "elapsed_ms": {"type": "number"},
            "snapshot": {"type": "object"}, "evidence": {"type": "array"}, "quotes": {"type": "array"},
            "continuation": {"type": "object"}, "budget": {"type": "object"},
            "warnings": {"type": "array"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="search_collection_batch_tool",
    profiles=_EVIDENCE_PROFILES,
    mcp_order=38,
    typed_schema_fields=("questions",),
    cli_mapping=CliMapping(
        command="search-collection-batch",
        help="Search several questions against a local collection.",
        arguments=(
            CliArgument("store_path", ("--store-path",), "Packed Collection file."),
            CliArgument("questions", ("--questions-json",), "JSON array of questions.", decode_json=True),
            CliArgument("store_dir", ("--store-dir",)),
            CliArgument("collection_id", ("--collection-id",)),
            CliArgument("limit", ("--limit",)),
            CliArgument("document_ids", ("--document-id",), options={"action": "append"}),
            CliArgument("response_profile", ("--response-profile",)),
            CliArgument("route", ("--route",)),
            CliArgument("filters", ("--filters-json",), decode_json=True),
            CliArgument("include_evidence", ("--include-evidence",), options={"action": "store_true", "default": None}),
            CliArgument("max_response_tokens", ("--max-response-tokens",)),
            CliArgument("cursor", ("--cursor",)),
        ),
        order=14,
        success_statuses=("ok", "partial"),
    ),
)


VALIDATE_IR = ToolSpec(
    name="documa_validate_ir",
    title="Validate IR against the Documa schema",
    description="Validate an IR JSON file against the published documa.schema.json contract.",
    input_schema={
        "type": "object",
        "properties": {
            "ir_path": {"type": "string"},
        },
        "required": ["ir_path"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "valid": {"type": "boolean"},
            "violations": {"type": "array"},
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="validate_ir_tool",
    profiles=frozenset({"admin"}),
    cli_mapping=CliMapping(
        command="validate-ir",
        help="Validate an IR JSON file against the Documa schema.",
        arguments=(CliArgument("ir_path", help="Path to documa.ir.json."),),
        before="delete-document",
        custom_dispatch=True,
    ),
)


LOAD_SKILL = ToolSpec(
    name="documa_load_skill",
    title="Load a bounded dynamic skill bundle",
    description=(
        "Select skills from the precompiled local catalog, navigate required blocks and dependencies, "
        "and return a source-preserving SkillBundle plus an optional virtual SKILL.md under a real token budget."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "task": {"type": "string"},
            "skill_names": {"type": ["array", "null"], "items": {"type": "string"}},
            "max_tokens": {
                "type": ["integer", "null"],
                "minimum": 256,
                "maximum": 8000,
                "default": None,
                "description": "Optional explicit bundle budget; null uses Documa's automatic safe budget.",
            },
            "max_skills": {"type": "integer", "minimum": 1, "maximum": 3, "default": 3},
            "store_dir": {"type": "string", "default": ".documa"},
            "refresh": {"type": "boolean", "default": False},
            "render": {"type": "boolean", "default": True},
        },
        "required": ["task"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="load_skill_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=22,
    mcp_description="Load a deterministic, graph-aware skill bundle under a real token budget.",
    cli_mapping=CliMapping(
        command="load",
        help="Materialize a bounded skill bundle for a task.",
        arguments=(
            CliArgument(
                "task", help="Task description used for deterministic routing."
            ),
            CliArgument(
                "skill_names",
                ("--skill",),
                "Exact skill name or qualified root:name; repeatable.",
                options={"action": "append"},
            ),
            CliArgument(
                "max_tokens",
                ("--max-tokens",),
                "Optional explicit bundle budget; omitted uses Documa's automatic safe budget.",
            ),
            CliArgument("max_skills", ("--max-skills",)),
            CliArgument("store_dir", ("--store-dir",)),
            CliArgument("refresh", ("--refresh",), options={"action": "store_true"}),
            CliArgument(
                "no_render",
                ("--no-render",),
                options={"action": "store_true", "default": False},
                parameter="render",
                invert=True,
            ),
        ),
        group="skills",
        order=1,
        success_statuses=("ok", "warning"),
    ),
)


READ_SKILL_RESOURCE = ToolSpec(
    name="documa_read_skill_resource",
    title="Read a selected skill resource",
    description="Read only an indexed text reference from a selected skill; scripts and assets are never executed or returned as text.",
    input_schema={
        "type": "object",
        "properties": {
            "skill_id": {"type": "string"},
            "resource_path": {"type": "string"},
            "block_ids": {"type": ["array", "null"], "items": {"type": "string"}},
            "max_tokens": {
                "type": "integer",
                "minimum": 1,
                "maximum": 8000,
                "default": 1200,
            },
            "cursor": {"type": "integer", "minimum": 0, "default": 0},
            "store_dir": {"type": "string", "default": ".documa"},
        },
        "required": ["skill_id", "resource_path"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="read_skill_resource_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=23,
    mcp_description="Read a selected text reference without executing scripts or loading assets.",
    cli_mapping=CliMapping(
        command="read-resource",
        help="Read a selected indexed text resource.",
        arguments=(
            CliArgument("skill_id"),
            CliArgument("resource_path"),
            CliArgument("block_ids", ("--block-id",), options={"action": "append"}),
            CliArgument("max_tokens", ("--max-tokens",)),
            CliArgument("cursor", ("--cursor",)),
            CliArgument("store_dir", ("--store-dir",)),
        ),
        group="skills",
        order=2,
        success_statuses=("ok", "warning"),
    ),
)


SYNC_SKILLS = ToolSpec(
    name="documa_sync_skills",
    title="Synchronize configured skill roots",
    description="Compile changed local skills, tombstone missing generations, and atomically rebuild the derived catalog index.",
    input_schema={
        "type": "object",
        "properties": {
            "roots": {
                "type": ["array", "null"],
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "path": {"type": "string"},
                        "priority": {"type": "integer", "default": 0},
                        "enabled": {"type": "boolean", "default": True},
                        "trusted": {"type": "boolean", "default": True},
                        "allow_native_scan_overlap": {
                            "type": "boolean",
                            "default": False,
                            "description": "Explicit opt-in for roots that overlap Codex/shared native skill scan paths.",
                        },
                    },
                    "required": ["id", "path"],
                },
            },
            "store_dir": {"type": "string", "default": ".documa"},
        },
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="sync_skills_tool",
    profiles=frozenset({"admin"}),
    mcp_order=24,
    mcp_description="Synchronize explicitly configured trusted local skill roots.",
    cli_mapping=CliMapping(
        command="sync",
        help="Incrementally compile configured skill roots.",
        arguments=(CliArgument("store_dir", ("--store-dir",)),),
        group="skills",
        success_statuses=("ok", "warning"),
    ),
)


SKILL_STATUS = ToolSpec(
    name="documa_skill_status",
    title="Inspect the skill store",
    description="Report configured roots, active/superseded/missing skill generations, and index availability.",
    input_schema={
        "type": "object",
        "properties": {"store_dir": {"type": "string", "default": ".documa"}},
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="skill_status_tool",
    profiles=frozenset({"admin"}),
    mcp_order=25,
    mcp_description="Report skill catalog lifecycle and index health.",
    cli_mapping=CliMapping(
        command="status",
        help="Report dynamic skill store health.",
        arguments=(CliArgument("store_dir", ("--store-dir",)),),
        group="skills",
        order=3,
        success_statuses=("ok", "warning"),
    ),
)


INSPECT_SKILL_GRAPH = ToolSpec(
    name="documa_inspect_skill_graph",
    title="Inspect compiled skill graph metadata",
    description="Inspect the global skill catalog or one skill's blocks, resources, and authoritative graph edges.",
    input_schema={
        "type": "object",
        "properties": {
            "skill_id": {"type": ["string", "null"]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 100},
            "cursor": {"type": "integer", "minimum": 0, "default": 0},
            "store_dir": {"type": "string", "default": ".documa"},
        },
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="inspect_skill_graph_tool",
    profiles=frozenset({"admin"}),
    mcp_order=26,
    mcp_description="Inspect the global skill catalog or one compiled skill graph.",
    cli_mapping=CliMapping(
        command="graph",
        help="Inspect the catalog or one skill graph.",
        arguments=(
            CliArgument("skill_id", ("--skill-id",)),
            CliArgument("limit", ("--limit",)),
            CliArgument("cursor", ("--cursor",)),
            CliArgument("store_dir", ("--store-dir",)),
        ),
        group="skills",
        order=4,
        success_statuses=("ok", "warning"),
    ),
)


BUILD_CONTEXT = ToolSpec(
    name="documa_build_context",
    title="Project a source into shared ContextIR",
    description="Build a disposable, hash-bound ContextIR projection from a document IR, compiled skill, or explicit code files.",
    input_schema={
        "type": "object",
        "properties": {
            "source_kind": {"type": "string", "enum": ["document", "code", "skill"]},
            "source": {"type": "string"},
            "additional_sources": {
                "type": ["array", "null"],
                "items": {"type": "string"},
            },
            "context_id": {"type": ["string", "null"]},
            "store_dir": {"type": "string", "default": ".documa"},
            "output_path": {"type": ["string", "null"]},
        },
        "required": ["source_kind", "source"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="build_context_tool",
    profiles=frozenset({"admin"}),
    mcp_order=27,
    mcp_description="Project a document, code set, or compiled skill into shared ContextIR.",
    cli_mapping=CliMapping(
        command="context-build",
        help="Project a document, code set, or skill into ContextIR.",
        arguments=(
            CliArgument("source_kind"),
            CliArgument("source"),
            CliArgument(
                "additional_sources",
                ("--additional-source",),
                options={"action": "append"},
            ),
            CliArgument("context_id", ("--context-id",)),
            CliArgument("store_dir", ("--store-dir",)),
            CliArgument("output_path", ("--out",)),
        ),
        before="code-graph-watch",
    ),
)


CONTEXT_SEARCH = ToolSpec(
    name="documa_context_search",
    title="Search ContextIR with verified graph navigation",
    description="Return navigation candidates from lexical search and bounded typed-relation traversal; graph output is never final evidence.",
    input_schema={
        "type": "object",
        "properties": {
            "context_ir_path": {"type": "string"},
            "query": {"type": "string"},
            "expected_source_digest": {"type": ["string", "null"]},
            "route": {
                "type": "string",
                "enum": ["auto", "lexical-first", "graph-first", "overview"],
                "default": "auto",
            },
            "intent": {
                "type": ["string", "null"],
                "enum": ["lookup", "explore", "impact", "trace", "overview", None],
            },
            "seed_block_ids": {"type": ["array", "null"], "items": {"type": "string"}},
            "target_block_ids": {
                "type": ["array", "null"],
                "items": {"type": "string"},
            },
            "direction": {
                "type": ["string", "null"],
                "enum": ["incoming", "outgoing", "both", None],
            },
            "allow_semantic_edges": {"type": "boolean", "default": False},
            "max_hops": {"type": "integer", "minimum": 0, "maximum": 2, "default": 1},
            "max_graph_nodes": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 12,
            },
            "max_evidence_blocks": {
                "type": "integer",
                "minimum": 1,
                "maximum": 3,
                "default": 3,
            },
            "max_navigation_tokens": {"type": ["integer", "null"], "minimum": 1},
            "max_navigation_bytes": {"type": ["integer", "null"], "minimum": 1},
        },
        "required": ["context_ir_path", "query"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="context_search_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=28,
    mcp_description="Search ContextIR; graph paths are navigation rather than evidence.",
    cli_mapping=CliMapping(
        command="context-search",
        help="Search ContextIR with bounded graph navigation.",
        arguments=(
            CliArgument("context_ir_path"),
            CliArgument("query"),
            CliArgument("expected_source_digest", ("--expected-source-digest",)),
            CliArgument("route", ("--route",)),
            CliArgument(
                "intent",
                ("--intent",),
                options={
                    "choices": ["lookup", "explore", "impact", "trace", "overview"]
                },
            ),
            CliArgument(
                "seed_block_ids", ("--seed-block-id",), options={"action": "append"}
            ),
            CliArgument(
                "target_block_ids", ("--target-block-id",), options={"action": "append"}
            ),
            CliArgument(
                "direction",
                ("--direction",),
                options={"choices": ["incoming", "outgoing", "both"]},
            ),
            CliArgument(
                "allow_semantic_edges",
                ("--allow-semantic-edges",),
                options={"action": "store_true"},
            ),
            CliArgument("max_hops", ("--max-hops",)),
            CliArgument("max_graph_nodes", ("--max-graph-nodes",)),
            CliArgument("max_evidence_blocks", ("--max-evidence-blocks",)),
            CliArgument("max_navigation_tokens", ("--max-navigation-tokens",)),
            CliArgument("max_navigation_bytes", ("--max-navigation-bytes",)),
        ),
        before="code-graph-watch",
        order=1,
    ),
)


CONTEXT_READ_BLOCKS = ToolSpec(
    name="documa_context_read_blocks",
    title="Read ContextIR evidence blocks",
    description="Read one to three selected blocks plus required blocks, verifying body and source hashes under a shared byte or real-token budget.",
    input_schema={
        "type": "object",
        "properties": {
            "context_ir_path": {"type": "string"},
            "block_ids": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {"type": "string"},
            },
            "required_block_ids": {
                "type": ["array", "null"],
                "items": {"type": "string"},
            },
            "expected_source_digest": {"type": ["string", "null"]},
            "total_max_tokens": {"type": ["integer", "null"], "minimum": 1},
            "total_max_bytes": {"type": ["integer", "null"], "minimum": 1},
        },
        "required": ["context_ir_path", "block_ids"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="context_read_blocks_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=29,
    mcp_description="Read hash-verified ContextIR bodies after navigation.",
    cli_mapping=CliMapping(
        command="context-read",
        help="Read selected ContextIR evidence blocks.",
        arguments=(
            CliArgument("context_ir_path"),
            CliArgument("block_ids", ("--block-id",), options={"action": "append"}),
            CliArgument(
                "required_block_ids",
                ("--required-block-id",),
                options={"action": "append"},
            ),
            CliArgument("expected_source_digest", ("--expected-source-digest",)),
            CliArgument("total_max_tokens", ("--total-max-tokens",)),
            CliArgument("total_max_bytes", ("--total-max-bytes",)),
        ),
        before="code-graph-watch",
        order=2,
    ),
)


SYNC_CODE_GRAPH = ToolSpec(
    name="documa_sync_code_graph",
    title="Synchronize a repository code graph",
    description="Incrementally index Python symbols, imports, calls, cycles, metrics, and source-hash evidence into a local SQLite sidecar.",
    input_schema={
        "type": "object",
        "properties": {
            "root": {"type": "string"},
            "source_roots": {"type": ["array", "null"], "items": {"type": "string"}},
            "include": {"type": ["array", "null"], "items": {"type": "string"}},
            "exclude": {"type": ["array", "null"], "items": {"type": "string"}},
            "analysis_profile": {
                "type": "string",
                "enum": ["hybrid", "syntax"],
                "default": "hybrid",
            },
            "document_paths": {"type": ["array", "null"], "items": {"type": "string"}},
            "languages": {
                "type": ["array", "null"],
                "items": {"type": "string", "enum": ["python", "rust"]},
            },
            "scip_path": {"type": ["string", "null"], "description": "Optional local TypeScript SCIP index."},
            "scip_commit": {"type": ["string", "null"], "description": "Full Git object ID for the SCIP sources."},
            "source_manifest_path": {"type": ["string", "null"], "description": "Local digest manifest for the SCIP sources."},
            "store_dir": {"type": "string", "default": ".documa"},
        },
        "required": ["root"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": False},
    handler_name="sync_code_graph_tool",
    profiles=frozenset({"admin"}),
    mcp_order=30,
    mcp_description="Incrementally synchronize a local Python repository graph.",
    cli_mapping=CliMapping(
        command="code-graph-sync",
        help="Incrementally index a Python repository graph.",
        arguments=(
            CliArgument("root"),
            CliArgument(
                "source_roots", ("--source-root",), options={"action": "append"}
            ),
            CliArgument("include", ("--include",), options={"action": "append"}),
            CliArgument("exclude", ("--exclude",), options={"action": "append"}),
            CliArgument("analysis_profile", ("--analysis-profile",)),
            CliArgument("store_dir", ("--store-dir",)),
            CliArgument(
                "document_paths", ("--document-path",), options={"action": "append"}
            ),
            CliArgument(
                "languages",
                ("--language",),
                options={"action": "append", "choices": ["python", "rust"]},
            ),
            CliArgument("scip_path", ("--scip-path",)),
            CliArgument("scip_commit", ("--scip-commit",)),
            CliArgument("source_manifest_path", ("--source-manifest-path",)),
        ),
        before="code-graph-watch",
        order=3,
        success_statuses=("ok", "warning"),
    ),
)


_CODE_GRAPH_VIEWS = {
    "view": {"type": "string", "enum": ["legacy", "map", "proof"], "default": "legacy"},
    "scope_paths": {"type": ["array", "null"], "items": {"type": "string"}},
    "anchor_from_diff": {"type": "boolean", "default": False},
    "cursor": {"type": ["string", "null"], "description": "Continuation for the same compact CodeGraph query."},
}


QUERY_CODE_GRAPH = ToolSpec(
    name="documa_query_code_graph",
    title="Query a proof-carrying repository graph",
    description="Navigate code, dependency, call, cycle, impact, and generation-diff paths. Graph paths remain navigation until source evidence is read.",
    input_schema={
        "type": "object",
        "properties": {
            "workspace_id": {"type": "string"},
            "query": {"type": ["string", "null"]},
            "intent": {
                "type": "string",
                "enum": [
                    "lookup",
                    "explore",
                    "dependencies",
                    "callers",
                    "callees",
                    "trace",
                    "impact",
                    "cycles",
                    "overview",
                    "diff",
                    "git_diff",
                    "tour",
                ],
                "default": "lookup",
            },
            "symbols": {"type": ["array", "null"], "items": {"type": "string"}},
            "targets": {"type": ["array", "null"], "items": {"type": "string"}},
            "max_hops": {"type": "integer", "minimum": 0, "maximum": 5, "default": 2},
            "max_nodes": {
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 12,
            },
            "max_evidence_blocks": {
                "type": "integer",
                "minimum": 1,
                "maximum": 3,
                "default": 3,
            },
            "include_possible": {"type": "boolean", "default": False},
            "expected_generation": {"type": ["string", "null"]},
            "max_navigation_tokens": {"type": ["integer", "null"], "minimum": 1},
            "max_navigation_bytes": {"type": ["integer", "null"], "minimum": 1},
            "max_response_tokens": {"type": ["integer", "null"], "minimum": 1},
            "base_ref": {"type": "string", "default": "HEAD"},
            "head_ref": {"type": "string", "default": "worktree"},
            "store_dir": {"type": "string", "default": ".documa"},
            **_CODE_GRAPH_VIEWS,
        },
        "required": ["workspace_id"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="query_code_graph_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=31,
    mcp_description="Query code, dependency, call, cycle, impact, or generation-diff paths.",
    cli_mapping=CliMapping(
        command="code-graph-query",
        help="Query code, dependency, call, cycle, or impact paths.",
        arguments=(
            CliArgument("workspace_id"),
            CliArgument("query", options={"nargs": "?"}),
            CliArgument("intent", ("--intent",)),
            CliArgument("symbols", ("--symbol",), options={"action": "append"}),
            CliArgument("targets", ("--target",), options={"action": "append"}),
            CliArgument("max_hops", ("--max-hops",)),
            CliArgument("max_nodes", ("--max-nodes",)),
            CliArgument("max_evidence_blocks", ("--max-evidence-blocks",)),
            CliArgument(
                "include_possible",
                ("--include-possible",),
                options={"action": "store_true"},
            ),
            CliArgument("expected_generation", ("--expected-generation",)),
            CliArgument("max_navigation_tokens", ("--max-navigation-tokens",)),
            CliArgument("max_navigation_bytes", ("--max-navigation-bytes",)),
            CliArgument(
                "max_response_tokens",
                ("--max-response-tokens",),
                "Limit the full explore or compact response.",
            ),
            CliArgument("base_ref", ("--base-ref",)),
            CliArgument("head_ref", ("--head-ref",)),
            CliArgument("view", ("--view",)),
            CliArgument("scope_paths", ("--scope-path",), options={"action": "append"}),
            CliArgument("anchor_from_diff", ("--anchor-from-diff",), options={"action": "store_true"}),
            CliArgument("cursor", ("--cursor",)),
            CliArgument(
                "format",
                ("--format",),
                options={"default": "json", "choices": ["json", "markdown"]},
                bind=False,
            ),
            CliArgument("store_dir", ("--store-dir",)),
        ),
        before="diff",
        custom_dispatch=True,
    ),
)


READ_CODE_EVIDENCE = ToolSpec(
    name="documa_read_code_evidence",
    title="Read hash-verified code evidence",
    description="Read one to three indexed symbols from their authoritative source files and reject generation, file, or body hash drift.",
    input_schema={
        "type": "object",
        "properties": {
            "workspace_id": {"type": "string"},
            "include_evidence_receipt": _INCLUDE_EVIDENCE_RECEIPT,
            "block_ids": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "items": {"type": "string"},
            },
            "expected_generation": {"type": ["string", "null"]},
            "total_max_tokens": {"type": ["integer", "null"], "minimum": 1},
            "total_max_bytes": {"type": ["integer", "null"], "minimum": 1},
            "store_dir": {"type": "string", "default": ".documa"},
        },
        "required": ["workspace_id", "block_ids"],
    },
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string"},
            "blocks": _EVIDENCE_ITEMS,
            "evidence_receipt": _EVIDENCE_RECEIPT_SCHEMA,
        },
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="read_code_evidence_tool",
    profiles=frozenset({"advanced", "admin"}),
    mcp_order=32,
    mcp_description="Read source-hash verified repository symbols after graph navigation.",
    cli_mapping=CliMapping(
        command="code-graph-read",
        help="Read hash-verified code evidence blocks.",
        arguments=(
            CliArgument("workspace_id"),
            CliArgument("block_ids", ("--block-id",), options={"action": "append"}),
            CliArgument("expected_generation", ("--expected-generation",)),
            CliArgument("total_max_tokens", ("--total-max-tokens",)),
            CliArgument("total_max_bytes", ("--total-max-bytes",)),
            CliArgument("store_dir", ("--store-dir",)),
            _EVIDENCE_RECEIPT_FLAG,
        ),
        before="diff",
        order=1,
    ),
)


CODE_CONTEXT = ToolSpec(
    name="documa_code_context",
    title="Retrieve bounded repository code context",
    description="Agent-oriented one-call graph navigation plus hash-verified evidence, with exact edges by default and an explicit uncertainty receipt.",
    input_schema={
        "type": "object",
        "properties": {
            "workspace_id": {"type": "string"},
            "query": {"type": "string"},
            "intent": {
                "type": "string",
                "enum": [
                    "lookup",
                    "explore",
                    "dependencies",
                    "callers",
                    "callees",
                    "trace",
                    "impact",
                    "cycles",
                    "overview",
                    "diff",
                    "git_diff",
                    "tour",
                ],
                "default": "lookup",
            },
            "symbols": {"type": ["array", "null"], "items": {"type": "string"}},
            "targets": {"type": ["array", "null"], "items": {"type": "string"}},
            "max_hops": {"type": "integer", "minimum": 0, "maximum": 5, "default": 2},
            "include_possible": {"type": "boolean", "default": False},
            "expected_generation": {"type": ["string", "null"]},
            "total_max_tokens": {
                "type": ["integer", "null"],
                "minimum": 1,
                "default": 2000,
            },
            "total_max_bytes": {"type": ["integer", "null"], "minimum": 1},
            "max_response_tokens": {"type": ["integer", "null"], "minimum": 1},
            "base_ref": {"type": "string", "default": "HEAD"},
            "head_ref": {"type": "string", "default": "worktree"},
            "store_dir": {"type": "string", "default": ".documa"},
            **_CODE_GRAPH_VIEWS,
        },
        "required": ["workspace_id", "query"],
    },
    output_schema={
        "type": "object",
        "properties": {"status": {"type": "string"}},
        "required": ["status"],
    },
    annotations={"readOnlyHint": True},
    handler_name="code_context_tool",
    profiles=frozenset({"agent", "advanced", "admin"}),
    mcp_order=33,
    mcp_description="Return bounded proof paths and verified code evidence in one agent call.",
)


TOOL_SPECS = (
    PARSE,
    EXPORT,
    PROCESS,
    INGEST_MAILBOX,
    INSPECT,
    SUMMARIZE,
    VIEW,
    LIST_BLOCKS,
    INSPECT_BLOCK,
    READ_BLOCK,
    READ_BLOCKS,
    SEARCH_BLOCKS,
    BLOCK_TREE,
    BLOCK_XREF,
    BENCHMARK,
    DOCTOR,
    CITE_BLOCK,
    CITE_CHUNK,
    RENDER_CITATION,
    SOURCE_WINDOW,
    VERIFY_CITATIONS,
    VERIFY_CITATION_FRAGMENTS,
    VERIFY_EVIDENCE,
    INGEST,
    LIST_DOCUMENTS,
    INSPECT_STORE,
    INDEX_COLLECTION,
    PACK_COLLECTION,
    EXPORT_COLLECTION_IR,
    SNAPSHOT_COLLECTION,
    SEARCH_COLLECTION,
    SEARCH_COLLECTION_BATCH,
    QUERY_PASSAGES,
    VALIDATE_IR,
    LOAD_SKILL,
    READ_SKILL_RESOURCE,
    SYNC_SKILLS,
    SKILL_STATUS,
    INSPECT_SKILL_GRAPH,
    BUILD_CONTEXT,
    CONTEXT_SEARCH,
    CONTEXT_READ_BLOCKS,
    SYNC_CODE_GRAPH,
    QUERY_CODE_GRAPH,
    READ_CODE_EVIDENCE,
    CODE_CONTEXT,
)

TOOL_BY_NAME = {spec.name: spec for spec in TOOL_SPECS}

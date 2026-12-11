"""Documa command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from documa.codegraph import (
    CodeGraphError,
    clear_code_graph,
    code_graph_status,
    watch_code_graph,
)
from documa.codegraph.tour import render_tour_markdown
from documa.core.ir import to_plain_data
from documa.core.version import __version__
from documa.demo import run_block_reading_demo
from documa.interfaces import delete_document_tool, list_documa_tools
from documa.interfaces.tool_catalog import (
    INGEST,
    INSPECT_BLOCK,
    QUERY_CODE_GRAPH,
    READ_BLOCK,
    SYNC_CODE_GRAPH,
    TOOL_SPECS,
    VALIDATE_IR,
    VIEW,
)


def _emit_json(data: dict[str, Any], *, exit_code: int = 0) -> int:
    sys.stdout.write(json.dumps(to_plain_data(data), ensure_ascii=False, indent=2))
    sys.stdout.write("\n")
    return exit_code


def _register_tool_commands(
    subparsers: argparse._SubParsersAction,
    *,
    before: str | None = None,
    group: str | None = None,
) -> None:
    specs = [
        (mapping.order, spec)
        for spec in TOOL_SPECS
        if (mapping := spec.cli_mapping) is not None
        and mapping.group == group
        and mapping.before == before
    ]
    for _, spec in sorted(specs, key=lambda item: item[0]):
        spec.add_cli_command(subparsers)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="documa", description="LLM-ready document understanding package."
    )
    parser.add_argument("--version", action="store_true", help="Show Documa version.")

    subparsers = parser.add_subparsers(dest="command")

    _register_tool_commands(subparsers, before="block-demo")

    demo_cmd = subparsers.add_parser(
        "block-demo", help="Run a block-based reading trace demo for a PDF."
    )
    demo_cmd.add_argument("source", help="Path to the source PDF.")
    demo_cmd.add_argument(
        "--question",
        required=True,
        help="Question to answer through block-based reading.",
    )
    demo_cmd.add_argument(
        "--out", help="Output directory for IR, blocks, and trace JSON."
    )
    demo_cmd.add_argument(
        "--lang", default="auto", help="Comma-separated language hints."
    )
    demo_cmd.add_argument(
        "--top-k",
        type=int,
        default=3,
        help="Number of metadata-selected blocks to read.",
    )
    demo_cmd.add_argument(
        "--max-chars-per-block",
        type=int,
        default=2000,
        help="Maximum body characters loaded for each selected block.",
    )

    tools_cmd = subparsers.add_parser("tools", help="List Documa tool-calling schemas.")
    tools_cmd.add_argument(
        "--profile", choices=["agent", "advanced", "admin"], default="admin"
    )

    skills_cmd = subparsers.add_parser(
        "skills", help="Configure, compile, load, and inspect dynamic Agent Skills."
    )
    skills_subparsers = skills_cmd.add_subparsers(dest="skills_command", required=True)
    skill_root_cmd = skills_subparsers.add_parser(
        "root-add", help="Add or update one trusted local skill root."
    )
    skill_root_cmd.add_argument("root_id", help="Stable lowercase root identifier.")
    skill_root_cmd.add_argument(
        "path", help="Local directory containing skill folders."
    )
    skill_root_cmd.add_argument("--priority", type=int, default=0)
    skill_root_cmd.add_argument("--disabled", action="store_true")
    skill_root_cmd.add_argument("--untrusted", action="store_true")
    skill_root_cmd.add_argument(
        "--allow-native-scan-overlap",
        action="store_true",
        help="Explicitly allow this trusted root to overlap Codex/shared native skill scan paths.",
    )
    skill_root_cmd.add_argument("--store-dir", default=".documa")

    _register_tool_commands(skills_subparsers, group="skills")

    _register_tool_commands(subparsers, before="code-graph-watch")

    code_watch_cmd = subparsers.add_parser(
        "code-graph-watch", help="Refresh an explicit repository until interrupted."
    )
    SYNC_CODE_GRAPH.add_cli_arguments(code_watch_cmd)

    code_status_cmd = subparsers.add_parser(
        "code-graph-status", help="Inspect the indexed scope and source freshness."
    )
    code_clear_cmd = subparsers.add_parser(
        "code-graph-clear", help="Clear one workspace's derived code graph records."
    )
    for command in (code_status_cmd, code_clear_cmd):
        command.add_argument("workspace_id")
        command.add_argument("--store-dir", default=".documa")
    code_clear_cmd.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm removal of the derived index records.",
    )

    _register_tool_commands(subparsers, before="diff")

    diff_cmd = subparsers.add_parser(
        "diff", help="Structured diff between two Documa IR JSON files."
    )
    diff_cmd.add_argument("actual", help="Path to the actual IR JSON.")
    diff_cmd.add_argument("expected", help="Path to the expected IR JSON.")

    _register_tool_commands(subparsers, before="delete-document")

    delete_document_cmd = subparsers.add_parser(
        "delete-document", help="Delete a document from the local store."
    )
    delete_document_cmd.add_argument(
        "document_id", help="Registry document id (doc-...)."
    )
    delete_document_cmd.add_argument(
        "--store-dir", help="Document store directory."
    )
    delete_document_cmd.add_argument("--store-path", help="Packed Collection file.")
    delete_document_cmd.add_argument(
        "--yes", action="store_true", help="Confirm deletion."
    )
    delete_document_cmd.add_argument(
        "--no-update-index",
        action="store_true",
        help="Skip the incremental collection index update after delete.",
    )

    _register_tool_commands(subparsers)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.version:
        return _emit_json({"documa_version": __version__})

    group = "skills" if args.command == "skills" else None
    command = args.skills_command if group else args.command
    for spec in TOOL_SPECS:
        mapping = spec.cli_mapping
        if (
            mapping
            and not mapping.custom_dispatch
            and mapping.group == group
            and mapping.command == command
        ):
            try:
                arguments = spec.cli_arguments(args)
            except json.JSONDecodeError as exc:
                return _emit_json(
                    {
                        "status": "error",
                        "code": "SEARCH_FILTERS_INVALID",
                        "message": f"Invalid JSON for --filters-json: {exc.msg}.",
                    },
                    exit_code=1,
                )
            payload = spec.handler()(**arguments)
            return _emit_json(
                payload,
                exit_code=0 if payload.get("status") in mapping.success_statuses else 1,
            )

    if args.command == "view":
        payload = VIEW.handler()(
            source=None if args.from_ir else args.target,
            ir_path=args.target if args.from_ir else None,
            **VIEW.cli_arguments(args),
        )
        if payload.get("status") != "ok" or args.out or args.format == "json":
            return _emit_json(
                payload, exit_code=0 if payload.get("status") == "ok" else 1
            )
        sys.stdout.write(str(payload.get("content") or ""))
        if not str(payload.get("content") or "").endswith("\n"):
            sys.stdout.write("\n")
        return 0

    if args.command == "block":
        if args.read or args.include_evidence_receipt:
            payload = READ_BLOCK.handler()(**READ_BLOCK.cli_arguments(args))
        else:
            payload = INSPECT_BLOCK.handler()(**INSPECT_BLOCK.cli_arguments(args))
        return _emit_json(payload, exit_code=0 if payload.get("status") == "ok" else 1)

    if args.command == "block-demo":
        payload = run_block_reading_demo(
            source=args.source,
            question=args.question,
            out=args.out,
            lang=args.lang,
            top_k=args.top_k,
            max_chars_per_block=args.max_chars_per_block,
        )
        return _emit_json(payload, exit_code=0 if payload.get("status") == "ok" else 1)

    if args.command == "tools":
        return _emit_json(
            {
                "status": "ok",
                "profile": args.profile,
                "tools": list_documa_tools(profile=args.profile),
            }
        )

    if args.command == "skills":
        if args.skills_command == "root-add":
            from documa.skills import add_skill_root

            try:
                payload = add_skill_root(
                    args.root_id,
                    args.path,
                    priority=args.priority,
                    enabled=not args.disabled,
                    trusted=not args.untrusted,
                    allow_native_scan_overlap=args.allow_native_scan_overlap,
                    store_dir=args.store_dir,
                )
            except (OSError, ValueError) as exc:
                return _emit_json(
                    {
                        "status": "error",
                        "code": "SKILL_CONFIG_INVALID",
                        "message": str(exc),
                    },
                    exit_code=1,
                )
            return _emit_json({"status": "ok", **payload})

    if args.command in {"code-graph-status", "code-graph-clear", "code-graph-watch"}:
        try:
            if args.command == "code-graph-status":
                return _emit_json(code_graph_status(args.workspace_id, args.store_dir))
            if args.command == "code-graph-clear":
                if not args.confirm:
                    raise CodeGraphError(
                        "CODE_GRAPH_CONFIRMATION_REQUIRED",
                        "Pass --confirm to clear the derived index.",
                    )
                return _emit_json(clear_code_graph(args.workspace_id, args.store_dir))
            for update in watch_code_graph(
                args.root,
                source_roots=args.source_roots,
                include=args.include,
                exclude=args.exclude,
                analysis_profile=args.analysis_profile,
                store_dir=args.store_dir,
                document_paths=args.document_paths,
                languages=args.languages,
            ):
                sys.stderr.write(json.dumps(update, ensure_ascii=False) + "\n")
                sys.stderr.flush()
        except KeyboardInterrupt:
            return _emit_json({"status": "stopped"})
        except CodeGraphError as exc:
            return _emit_json(
                {"status": "error", "code": exc.code, "message": str(exc)}, exit_code=1
            )

    if args.command == "code-graph-query":
        if args.format == "markdown" and (args.intent != "tour" or args.view != "legacy"):
            return _emit_json(
                {
                    "status": "error",
                    "code": "CODE_GRAPH_FORMAT_INVALID",
                    "message": "Markdown output requires --intent tour in the legacy view.",
                },
                exit_code=1,
            )
        payload = QUERY_CODE_GRAPH.handler()(**QUERY_CODE_GRAPH.cli_arguments(args))
        if args.format == "markdown" and payload.get("status") == "ok":
            sys.stdout.write(render_tour_markdown(payload))
            return 0
        return _emit_json(payload, exit_code=0 if payload.get("status") in {"ok", "partial"} else 1)

    if args.command == "diff":
        from documa.quality.ir_diff import diff_documents

        try:
            actual = json.loads(Path(args.actual).read_text(encoding="utf-8"))
            expected = json.loads(Path(args.expected).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return _emit_json(
                {"status": "error", "message": f"Cannot read IR JSON: {exc}"},
                exit_code=1,
            )
        payload = diff_documents(actual, expected)
        return _emit_json(payload, exit_code=0 if payload.get("status") == "ok" else 1)

    if args.command == "ingest":
        if args.rebuild_index:
            if args.store_path is not None:
                return _emit_json(
                    {"status": "error", "code": "COLLECTION_INDEX_REQUIRED",
                     "message": "The packed Collection commits index changes with ingestion."}, exit_code=1,
                )
            from documa.collections.registry import rebuild_index

            payload = rebuild_index(store_dir=args.store_dir or ".documa")
            return _emit_json(
                payload, exit_code=0 if payload.get("status") == "ok" else 1
            )
        if not args.source:
            return _emit_json(
                {
                    "status": "error",
                    "message": "ingest requires a source path (or --rebuild-index).",
                },
                exit_code=1,
            )
        payload = INGEST.handler()(**INGEST.cli_arguments(args))
        return _emit_json(payload, exit_code=0 if payload.get("status") == "ok" else 1)

    if args.command == "delete-document":
        payload = delete_document_tool(
            document_id=args.document_id,
            store_dir=args.store_dir,
            yes=args.yes,
            update_index=not args.no_update_index,
            store_path=args.store_path,
        )
        return _emit_json(payload, exit_code=0 if payload.get("status") == "ok" else 1)

    if args.command == "validate-ir":
        payload = VALIDATE_IR.handler()(**VALIDATE_IR.cli_arguments(args))
        if payload.get("code") == "IR_LOAD_FAILED":
            return _emit_json(
                {
                    "status": "error",
                    "ir_path": args.ir_path,
                    "message": f"Cannot read IR JSON: {payload['message']}",
                },
                exit_code=1,
            )
        return _emit_json(payload, exit_code=0 if payload.get("valid") else 1)

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

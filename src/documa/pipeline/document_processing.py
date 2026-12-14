"""Materialize, parse, process, and persist a document through the default pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from documa.adapters.base import ParseOptions
from documa.adapters.registry import adapter_for_source
from documa.core.errors import DocumaError
from documa.core.ir import DocumentIR, to_plain_data
from documa.exporters import (
    BlockJsonExporter,
    ExportOptions,
    JsonExporter,
    MarkdownExporter,
    RagJsonExporter,
)
from documa.pipeline.base import PipelineContext
from documa.pipeline.evidence import capture_local_source, stamp_document_snapshot
from documa.pipeline.runner import run_default_pipeline
from documa.pipeline.source_cache import process_cached_source
from documa.search.sidecar import build_search_sidecar
from documa.sources import MaterializedSource
from documa.storage.payloads import write_payload


def document_error_payload(exc: DocumaError) -> dict[str, Any]:
    payload = exc.to_dict()
    payload["status"] = "error"
    return payload


_ADAPTER_DISTRIBUTIONS = {
    "pymupdf": "PyMuPDF",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "html": "beautifulsoup4",
    "msg": "extract-msg",
    "ipynb": "nbformat",
}


def _stamp_provenance(
    document: DocumentIR, pipeline_profile: str | None = None
) -> None:
    """Record producer/adapter versions and the pipeline profile on the IR."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        document.producer_version = version("documa")
    except PackageNotFoundError:
        document.producer_version = None
    distribution = _ADAPTER_DISTRIBUTIONS.get(document.parser or "")
    if distribution:
        try:
            document.adapter_version = f"{document.parser}/{version(distribution)}"
        except PackageNotFoundError:
            document.adapter_version = None
    document.pipeline_profile = pipeline_profile


def parse_document(
    source: str,
    out: str | None = None,
    lang: str = "auto",
    progress: str = "text",
    pdf_provider: str = "auto",
    office_provider: str = "auto",
    source_url: str | None = None,
) -> dict[str, Any]:
    try:
        return process_cached_source(
            source,
            source_url,
            out,
            {
                "operation": "parse",
                "lang": lang,
                "progress": progress,
                "pdf_provider": pdf_provider,
                "office_provider": office_provider,
            },
            lambda resolved, output: _parse_local_document_tool(
                resolved.path,
                output,
                lang,
                progress,
                pdf_provider,
                office_provider,
                resolved,
            ),
        )
    except DocumaError as exc:
        return document_error_payload(exc)


def _parse_local_document_tool(
    source: str,
    out: str | None,
    lang: str,
    progress: str,
    pdf_provider: str,
    office_provider: str,
    resolved: MaterializedSource,
) -> dict[str, Any]:
    output_dir = Path(out) if out else None
    asset_dir = output_dir / "assets" if output_dir else None
    local = capture_local_source(source, output_dir, bool(resolved.provenance))
    languages = [part.strip() for part in lang.split(",") if part.strip()]

    try:
        document = adapter_for_source(
            source,
            pdf_provider=pdf_provider,
            office_provider=office_provider,
        ).parse(
            source,
            ParseOptions(
                languages=languages or ["auto"],
                asset_dir=asset_dir,
                metadata={"progress": progress},
            ),
        )
    except DocumaError as exc:
        return document_error_payload(exc)

    resolved.stamp(document)
    _stamp_provenance(document)
    if output_dir:
        stamp_document_snapshot(
            document,
            source=source,
            output_dir=output_dir,
            local=local,
            settings={
                "language": lang,
                "pdf_provider": pdf_provider,
                "office_provider": office_provider,
            },
        )
    payload = to_plain_data(document)
    output_path = None
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "documa.ir.json"
        write_payload(output_path, payload)

    return {
        "status": "ok",
        "document_id": document.id,
        "page_count": document.page_count,
        "parser": document.parser,
        "output_path": str(output_path) if output_path else None,
        "document": None if output_path else payload,
        **({"source_access": resolved.provenance} if resolved.provenance else {}),
    }


def process_document(
    source: str,
    out: str | None = None,
    lang: str = "auto",
    max_chars: int = 1200,
    export_formats: list[str] | str | None = None,
    ocr: bool = False,
    pdf_provider: str = "auto",
    office_provider: str = "auto",
    keyword_provider: str = "lingxi",
    source_url: str | None = None,
    office_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        return process_cached_source(
            source,
            source_url,
            out,
            {
                "operation": "process",
                "lang": lang,
                "max_chars": max_chars,
                "export_formats": export_formats,
                "ocr": ocr,
                "pdf_provider": pdf_provider,
                "office_provider": office_provider,
                "keyword_provider": keyword_provider,
                **({"office_options": office_options} if office_options else {}),
            },
            lambda resolved, output: _process_local_document_tool(
                resolved.path,
                output,
                lang,
                max_chars,
                export_formats,
                ocr,
                pdf_provider,
                office_provider,
                keyword_provider,
                resolved,
                office_options,
            ),
        )
    except DocumaError as exc:
        return document_error_payload(exc)


def _process_local_document_tool(
    source: str,
    out: str | None,
    lang: str,
    max_chars: int,
    export_formats: list[str] | str | None,
    ocr: bool,
    pdf_provider: str,
    office_provider: str,
    keyword_provider: str,
    resolved: MaterializedSource,
    office_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    output_dir = Path(out) if out else None
    asset_dir = output_dir / "assets" if output_dir else None
    local = capture_local_source(source, output_dir, bool(resolved.provenance))
    languages = [part.strip() for part in lang.split(",") if part.strip()]
    if isinstance(export_formats, str):
        export_formats = [export_formats]
    export_formats = export_formats or []

    if office_options and (Path(source).suffix.lower() not in {".docx", ".pptx", ".xlsx", ".xls"}
                           or office_provider == "python"):
        return {"status": "error", "code": "RUST_OFFICE_MATH_UNAVAILABLE",
                "message": "Office options require a supported Rust Office input."}
    source_is_pdf = Path(source).suffix.casefold() == ".pdf"
    effective_pdf_provider = (
        "pymupdf" if ocr and source_is_pdf and pdf_provider == "auto" else pdf_provider
    )
    try:
        document = adapter_for_source(
            source,
            pdf_provider=effective_pdf_provider,
            office_provider=office_provider,
        ).parse(
            source,
            ParseOptions(languages=languages or ["auto"], asset_dir=asset_dir,
                         metadata={**office_options, "_math_max_chars": max_chars} if office_options else {}),
        )
    except DocumaError as exc:
        return document_error_payload(exc)

    resolved.stamp(document)
    if effective_pdf_provider != pdf_provider:
        document.metadata["pdf_provider"] = {
            "requested": pdf_provider,
            "actual": effective_pdf_provider,
            "fallback": True,
            "reason_code": "OCR_REQUIRES_PYMUPDF_RENDERER",
        }

    context = PipelineContext(
        settings={
            "max_chars": max_chars,
            "ocr": ocr,
            "source_path": str(Path(source).resolve()),
            "keyword_provider": keyword_provider,
        }
    )
    pipeline_run = run_default_pipeline(document, context, include_chunking=True)
    _stamp_provenance(
        pipeline_run.document, pipeline_profile="ocr" if ocr else "default"
    )
    if output_dir:
        stamp_document_snapshot(
            pipeline_run.document,
            source=source,
            output_dir=output_dir,
            local=local,
            settings={
                "language": lang,
                "ocr": ocr,
                "max_chars": max_chars,
                "pdf_provider": effective_pdf_provider,
                "office_provider": office_provider,
                "keyword_provider": keyword_provider,
                **({"office_options": office_options} if office_options else {}),
            },
        )
    payload = to_plain_data(pipeline_run.document)

    warnings = []
    for stage in pipeline_run.stage_results:
        reason = stage.report.get("skipped_reason")
        if stage.stage_name == "ocr" and ocr and reason:
            warnings.append(f"ocr: {reason}")
    reading_receipt = {}
    if resolved.provenance and not any(
        block.text and block.text.raw_text.strip()
        for page in pipeline_run.document.pages
        for block in page.blocks
    ):
        # Successful parsing of image pages does not mean the PDF was read.
        warnings.append("PDF_NO_READABLE_TEXT: the PDF has no extracted text.")
        reading_receipt = {
            "reading_status": "no_readable_text" if ocr else "ocr_required",
            "suggested_action": (
                "Inspect OCR diagnostics or PDF pages; do not report the document as read."
                if ocr
                else "Reprocess with ocr=true (requires documa[all]) before answering from this PDF."
            ),
        }
    output_path = None
    pipeline_report_path = None
    search_index_path = None
    export_paths: dict[str, str] = {}

    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "documa.ir.json"
        write_payload(output_path, payload)
        pipeline_report_path = output_dir / "pipeline_report.json"
        write_payload(pipeline_report_path, pipeline_run.report())
        search_index_path = output_dir / "documa.search.idx"
        build_search_sidecar(pipeline_run.document, search_index_path, ir_path=output_path)
        exporters = {
            "json": JsonExporter(),
            "markdown": MarkdownExporter(),
            "rag-json": RagJsonExporter(),
            "block-json": BlockJsonExporter(),
        }
        export_names = export_formats or ["rag-json"]
        for export_format in export_names:
            if export_format not in exporters:
                return {
                    "status": "error",
                    "message": f"Unsupported export format: {export_format}",
                }
            suffix = {
                "json": "json",
                "markdown": "md",
                "rag-json": "rag.json",
                "block-json": "blocks.json",
            }[export_format]
            export_path = output_dir / f"documa.{suffix}"
            write_payload(
                export_path,
                exporters[export_format].export(pipeline_run.document, ExportOptions()),
            )
            export_paths[export_format] = str(export_path)

    return {
        "status": "ok",
        "document_id": pipeline_run.document.id,
        "page_count": pipeline_run.document.page_count,
        "parser": pipeline_run.document.parser,
        "chunk_count": len(pipeline_run.document.chunks),
        "relation_count": len(pipeline_run.document.relations),
        "output_path": str(output_path) if output_path else None,
        "export_paths": export_paths,
        "warnings": warnings,
        "pipeline": pipeline_run.summary(),
        "pipeline_report_path": str(pipeline_report_path)
        if pipeline_report_path
        else None,
        "search_index_path": str(search_index_path) if search_index_path else None,
        "document": None if output_path else payload,
        **({"source_access": resolved.provenance} if resolved.provenance else {}),
        **reading_receipt,
    }

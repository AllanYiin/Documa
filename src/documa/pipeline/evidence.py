"""Capture and observe the source and index identity of file-backed DocumentIR."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from documa.core.evidence import (
    EvidenceReceipt,
    canonical_index_digest,
    make_evidence_receipt,
    normalize_digest,
    sha256_digest,
    utc_timestamp,
)
from documa.core.ir import DocumentIR, repair_surrogate_text
from documa.pipeline.page_refs import build_page_citation_map


def _identity(status: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        status.st_dev,
        status.st_ino,
        status.st_size,
        status.st_mtime_ns,
        status.st_ctime_ns,
    )


@dataclass(frozen=True)
class _FileRevision:
    digest: str
    identity: tuple[int, int, int, int, int]


def _observe_file(path: Path) -> _FileRevision:
    initial = path.stat()
    if not stat.S_ISREG(initial.st_mode):
        raise OSError("Evidence source must be a regular file")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if _identity(os.fstat(stream.fileno())) != _identity(initial):
            raise OSError("Evidence source changed before reading")
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        if _identity(os.fstat(stream.fileno())) != _identity(initial):
            raise OSError("Evidence source changed while reading")
    if _identity(path.stat()) != _identity(initial):
        raise OSError("Evidence source changed while reading")
    return _FileRevision(f"sha256:{digest.hexdigest()}", _identity(initial))


def capture_local_source(
    source: str, output_dir: Path | None, remote: bool
) -> _FileRevision | None:
    if output_dir is None or remote:
        return None
    try:
        return _observe_file(Path(source))
    except OSError:
        return None


def _index_digest(document: DocumentIR, digest: str, settings: dict[str, Any]) -> str:
    # Hash the IR locations and their raw/normalized text in published order.
    # Derived cache fields, output paths and times never affect the digest.
    pages = [
        {
            "page": page.page_number,
            "label": page.metadata.get("label"),
            "geometry": page.metadata.get("citation_geometry"),
            "rotation": page.rotation,
            "blocks": [
                [
                    block.id,
                    block.type.value,
                    block.order_index,
                    block.bbox,
                    block.text.raw_text if block.text else None,
                    block.text.normalized_text if block.text else None,
                ]
                for block in page.blocks
            ],
        }
        for page in document.pages
    ]
    projections = {
        "pages": pages,
        "blocks": [
            [
                block.id,
                block.type.value,
                block.parent_id,
                block.source_block_ids,
                block.page_refs,
                block.bbox_refs,
            ]
            for block in document.document_blocks
        ],
        "chunks": [
            [
                chunk.id,
                chunk.source_block_ids,
                chunk.page_refs,
                chunk.bbox_refs,
                chunk.text.raw_text,
            ]
            for chunk in document.chunks
        ],
    }
    encoded = repair_surrogate_text(
        json.dumps(projections, ensure_ascii=False, separators=(",", ":"))
    ).encode("utf-8")
    return canonical_index_digest(
        "document_ir",
        document.ir_version,
        {"document": digest},
        scope={"projection_digest": sha256_digest(encoded)},
        configuration={
            "parser": document.parser,
            "adapter": document.adapter_version,
            "producer": document.producer_version,
            "pipeline": document.pipeline_profile,
            "settings": settings,
        },
    )


def stamp_document_snapshot(
    document: DocumentIR,
    *,
    source: str,
    output_dir: Path,
    local: _FileRevision | None,
    settings: dict[str, Any],
) -> None:
    access = document.metadata.get("source_access")
    digest = (
        normalize_digest(access.get("sha256")) if isinstance(access, dict) else None
    )
    relative_source = None
    if local is not None:
        try:
            source_path = Path(source).resolve()
            if _identity(source_path.stat()) != local.identity:
                return
            digest = local.digest
            # Only paths under the output's containing directory are available
            # for standalone revalidation; the snapshot contains no absolute path.
            scope = output_dir.resolve().parent
            if scope != scope.parent and source_path.is_relative_to(scope):
                relative_source = source_path.relative_to(scope).as_posix()
        except (OSError, RuntimeError):
            return
    if digest:
        document.metadata["evidence_snapshot"] = {
            "version": 1,
            "source_digest": digest,
            "relative_source": relative_source,
            "index_digest": _index_digest(document, digest, settings),
            "generated_at": utc_timestamp(),
            "settings": settings,
        }


@dataclass(frozen=True)
class DocumentEvidence:
    document: DocumentIR
    source_digest: str | None
    observed_source_digest: str | None = None
    index_digest: str | None = None
    observed_index_digest: str | None = None
    generated_at: str | None = None
    unavailable_reason: str | None = None
    source_id: str | None = None

    def receipt(
        self,
        evidence_id: str,
        text: str | None,
        page_refs: list[int],
        source_block_ids: list[str],
    ) -> EvidenceReceipt:
        page_map = build_page_citation_map(self.document)
        locations = [page_map[str(page)] for page in page_refs if str(page) in page_map]
        numbered = self.document.parser in {"pymupdf", "rust_pdf"} and all(
            location["page_ref_kind"] == "physical_page_number_1_based"
            for location in locations
        )
        if locations and numbered:
            pages = [location["page_ref"] for location in locations]
            locator = {
                "kind": "page",
                **({"page": pages[0]} if len(pages) == 1 else {"pages": pages}),
            }
        elif locations:
            locator = {
                "kind": "structure",
                "positions": [
                    {"kind": item["page_ref_kind"], "label": item["citation_label"]}
                    if item["page_ref_kind"] != "physical_page_number_1_based"
                    else {"kind": "section", "ordinal": item["page_ref"]}
                    for item in locations
                ],
            }
        else:
            locator = {"kind": "block"}
        locator["source_block_ids"] = source_block_ids
        return make_evidence_receipt(
            source_kind="document",
            source_id=self.source_id or self.document.id,
            evidence_id=evidence_id,
            locator=locator,
            source_digest=self.source_digest,
            observed_source_digest=self.observed_source_digest,
            content_digest=sha256_digest(repair_surrogate_text(text).encode("utf-8"))
            if text is not None
            else None,
            index_digest=self.index_digest,
            observed_index_digest=self.observed_index_digest,
            schema_version=self.document.ir_version,
            generated_at=self.generated_at,
            unavailable_reason="evidence_missing"
            if text is None
            else self.unavailable_reason,
        )


def observe_packed_document_evidence(
    document: DocumentIR, document_id: str, observed_source: str | None,
) -> DocumentEvidence:
    snapshot = document.metadata.get("evidence_snapshot")
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        return DocumentEvidence(document, None, source_id=document_id, unavailable_reason="snapshot_unavailable")
    digest = normalize_digest(snapshot.get("source_digest"))
    settings = snapshot.get("settings")
    index = normalize_digest(snapshot.get("index_digest"))
    observed_index = _index_digest(document, digest, settings) if digest and isinstance(settings, dict) else None
    return DocumentEvidence(
        document, digest, normalize_digest(observed_source), index, observed_index,
        snapshot.get("generated_at") if isinstance(snapshot.get("generated_at"), str) else None,
        "source_missing" if observed_source is None else None, document_id,
    )


def observe_document_evidence(
    document: DocumentIR,
    ir_path: Path,
    *,
    registry_entry: dict[str, Any] | None = None,
) -> DocumentEvidence:
    snapshot = document.metadata.get("evidence_snapshot")
    access = document.metadata.get("source_access")
    remote = isinstance(access, dict)
    source_id = registry_entry["document_id"] if registry_entry else None
    if not isinstance(snapshot, dict) or snapshot.get("version") != 1:
        return DocumentEvidence(
            document,
            normalize_digest(access.get("sha256")) if remote else None,
            unavailable_reason="remote_not_revalidated"
            if remote
            else "snapshot_unavailable",
            source_id=source_id,
        )
    digest = normalize_digest(snapshot.get("source_digest"))
    settings = snapshot.get("settings")
    index = normalize_digest(snapshot.get("index_digest"))
    try:
        observed_index = (
            _index_digest(document, digest, settings)
            if digest and isinstance(settings, dict)
            else None
        )
    except (TypeError, ValueError):
        observed_index = None
    relative = snapshot.get("relative_source")
    observed, reason = None, "remote_not_revalidated" if remote else "source_forbidden"
    if not remote:
        try:
            candidate = None
            if registry_entry is not None:
                # Reading by registered ID authorizes the source already registered
                # under that ID, provided the registry and IR agree on its digest.
                registered = registry_entry.get("source_path")
                registered_digest = normalize_digest(registry_entry.get("content_hash"))
                if (
                    registry_entry.get("status") == "active"
                    and isinstance(registered, str)
                    and registered_digest
                    and registered_digest == digest
                ):
                    candidate = (
                        Path(registered) if Path(registered).is_absolute() else None
                    )
            elif isinstance(relative, str) and relative:
                scope = ir_path.resolve().parent.parent
                source = Path(relative)
                if (
                    scope != scope.parent
                    and not source.anchor
                    and ".." not in source.parts
                ):
                    resolved = (scope / source).resolve()
                    if resolved.is_relative_to(scope):
                        candidate = resolved
            if candidate is not None:
                observed = _observe_file(candidate).digest
                reason = None if observed_index else "snapshot_unavailable"
        except FileNotFoundError:
            reason = "source_missing"
        except PermissionError:
            reason = "source_forbidden"
        except (OSError, ValueError, RuntimeError):
            reason = "source_unavailable"
    generated_at = snapshot.get("generated_at")
    return DocumentEvidence(
        document,
        digest,
        observed,
        index,
        observed_index,
        generated_at if isinstance(generated_at, str) else None,
        reason,
        source_id,
    )

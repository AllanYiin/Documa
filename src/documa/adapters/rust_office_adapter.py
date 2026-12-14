"""Rust Office event-stream adapter for Documa IR."""

from __future__ import annotations

import base64
from hashlib import sha256 as content_sha256
from math import isfinite
from pathlib import Path
from typing import Any

from documa.adapters.base import ParseOptions, ParserAdapter
from documa.adapters.native_binding import (
    NativeBindingSpec,
    load_native_binding,
    native_exception_to_documa,
)
from documa.core.errors import DocumaError, DocumaErrorDetail
from documa.core.ir import (
    BlockIR,
    BlockType,
    Confidence,
    DocumentIR,
    ImageIR,
    PageIR,
    SpanIR,
    SpanStyle,
    TableIR,
    TextContent,
)
from documa.storage.assets import AssetStore, safe_asset_name


EXPECTED_PACKAGE_VERSION = "0.2.1"
EXPECTED_LAYOUT_CONTRACT = "office-layout-v1"
_RUST_OFFICE_BINDING = NativeBindingSpec(
    parser_id="rust_office",
    module_name="rust_office",
    identity_labels=("version", "contract"),
    expected_identity=(EXPECTED_PACKAGE_VERSION, EXPECTED_LAYOUT_CONTRACT),
    required_calls=("open", "capabilities"),
    not_installed_code="RUST_OFFICE_NOT_INSTALLED",
    incompatible_code="RUST_OFFICE_INCOMPATIBLE_VERSION",
    suggested_action=(
        "Reinstall Documa with its bundled Rust parser extensions, or select "
        "office_provider='python' for DOCX/PPTX."
    ),
)
_FALLBACK_CODES = {
    "RUST_OFFICE_NOT_INSTALLED",
    "RUST_OFFICE_INCOMPATIBLE_VERSION",
    "RUST_OFFICE_CAPABILITY_UNAVAILABLE",
}


def _load_rust_office() -> tuple[Any, str]:
    binding = load_native_binding(_RUST_OFFICE_BINDING)
    return binding.module, binding.identity["version"]


def _native_error(exc: Exception, source: Path) -> DocumaError:
    return native_exception_to_documa(
        exc,
        source=source,
        default_code="RUST_OFFICE_PARSE_FAILED",
        default_message=f"Unable to parse Office document: {source}",
        default_recoverable=False,
        suggested_action="Check that the file is valid, supported, and not encrypted.",
    )


def _mapping(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _layout_error(f"{field} must be an object.", field=field)
    return value


def _sequence(value: Any, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise _layout_error(f"{field} must be an array.", field=field)
    return value


def _layout_error(message: str, **context: Any) -> DocumaError:
    return DocumaError(
        DocumaErrorDetail(
            code="RUST_OFFICE_LAYOUT_INVALID",
            message=message,
            recoverable=False,
            context=context or None,
        )
    )


def _confidence(value: Any) -> Confidence:
    return {
        "high": Confidence.HIGH,
        "medium": Confidence.MEDIUM,
        "low": Confidence.LOW,
    }.get(str(value).casefold(), Confidence.UNKNOWN)


def _block_type(value: Any) -> BlockType:
    return {
        "heading": BlockType.HEADING,
        "paragraph": BlockType.PARAGRAPH,
        "text": BlockType.TEXT,
        "table": BlockType.TABLE,
        "image": BlockType.IMAGE,
        "chart": BlockType.CHART,
        "footnote": BlockType.FOOTNOTE,
        "endnote": BlockType.FOOTNOTE,
        "header": BlockType.PAGE_HEADER,
        "footer": BlockType.PAGE_FOOTER,
        "page_header": BlockType.PAGE_HEADER,
        "page_footer": BlockType.PAGE_FOOTER,
    }.get(str(value).casefold(), BlockType.UNKNOWN)


def _span_styles(values: Any) -> list[SpanStyle]:
    aliases = {
        "b": SpanStyle.BOLD,
        "bold": SpanStyle.BOLD,
        "i": SpanStyle.ITALIC,
        "italic": SpanStyle.ITALIC,
        "u": SpanStyle.UNDERLINE,
        "underline": SpanStyle.UNDERLINE,
        "superscript": SpanStyle.SUPERSCRIPT,
        "subscript": SpanStyle.SUBSCRIPT,
        "emphasis": SpanStyle.EMPHASIS,
    }
    return [
        aliases[item]
        for item in (str(value).casefold() for value in values or [])
        if item in aliases
    ]


def _bbox(value: Any, *, visual: bool) -> tuple[float, float, float, float] | None:
    if not visual or value is None:
        return None
    if not isinstance(value, list) or len(value) != 4:
        raise _layout_error("block.bbox must contain four coordinates.", value=value)
    try:
        x0, y0, x1, y1 = (float(item) for item in value)
    except (TypeError, ValueError) as exc:
        raise _layout_error(
            "block.bbox contains a non-numeric coordinate.", value=value
        ) from exc
    if not all(isfinite(item) for item in (x0, y0, x1, y1)) or x1 < x0 or y1 < y0:
        raise _layout_error("block.bbox has inverted coordinates.", value=value)
    return (x0, y0, x1, y1)


def _span(value: Any) -> SpanIR:
    span = _mapping(value, "span")
    text = str(span.get("text") or "")
    return SpanIR(
        id=str(span.get("id") or ""),
        text=TextContent(text),
        style=_span_styles(span.get("styles")),
        metadata=dict(span.get("metadata") or {}),
    )


def _block(value: Any, page_number: int, *, visual: bool) -> BlockIR:
    block = _mapping(value, "block")
    text = str(block.get("text") or "")
    metadata = dict(block.get("metadata") or {})
    bbox = _bbox(block.get("bbox"), visual=visual and metadata.get("visual") is not False)
    metadata["citation_geometry"] = "visual" if bbox is not None else "structural"
    metadata["office_layout_kind"] = str(block.get("kind") or "unknown")
    source_refs = [
        str(item)
        for item in _sequence(block.get("source_refs", []), "block.source_refs")
    ]
    return BlockIR(
        id=str(block.get("id") or ""),
        type=_block_type(block.get("kind")),
        page_number=page_number,
        text=TextContent(text) if text else None,
        bbox=bbox,
        spans=[
            _span(item) for item in _sequence(block.get("spans", []), "block.spans")
        ],
        confidence=_confidence(block.get("confidence")),
        order_index=int(block.get("order_index") or 0),
        source_refs=source_refs,
        metadata=metadata,
    )


def _table(value: Any) -> TableIR:
    table = _mapping(value, "table")
    rows = []
    for row in _sequence(table.get("rows", []), "table.rows"):
        rows.append(
            [
                None if cell is None else str(cell)
                for cell in _sequence(row, "table.row")
            ]
        )
    metadata = dict(table.get("metadata") or {})
    metadata["source_refs"] = [
        str(item)
        for item in _sequence(table.get("source_refs", []), "table.source_refs")
    ]
    return TableIR(
        id=str(table.get("id") or ""),
        block_id=str(table.get("block_id") or ""),
        rows=rows,
        confidence=Confidence.HIGH,
        metadata=metadata,
    )


def _page(value: Any, coordinate_space: str) -> tuple[PageIR, list[TableIR]]:
    unit = _mapping(value, "unit")
    number = int(unit.get("number") or 1)
    visual = coordinate_space == "slide_points"
    metadata = dict(unit.get("metadata") or {})
    metadata.update(
        {
            "source": str(unit.get("kind") or "office_unit"),
            "label": str(unit.get("label") or ""),
            "coordinate_space": coordinate_space,
            "citation_geometry": "visual" if visual else "structural",
            "hidden": bool(unit.get("hidden", False)),
        }
    )
    page = PageIR(
        id=str(unit.get("id") or f"office_unit_{number}"),
        page_number=number,
        width=float(unit.get("width") or 0.0),
        height=float(unit.get("height") or 0.0),
        blocks=[
            _block(item, number, visual=visual)
            for item in _sequence(unit.get("blocks", []), "unit.blocks")
        ],
        metadata=metadata,
    )
    tables = [_table(item) for item in _sequence(unit.get("tables", []), "unit.tables")]
    return page, tables


def _asset(
    value: Any,
    document: DocumentIR,
    asset_dir: Path | None,
    *,
    metadata_only: bool,
) -> None:
    asset = _mapping(value, "asset")
    sha256 = str(asset.get("sha256") or "")
    metadata = dict(asset.get("metadata") or {})
    asset_ref = None
    if metadata_only or metadata.get("data_omitted") is True:
        metadata["data_omitted"] = True
    else:
        try:
            data = base64.b64decode(str(asset.get("data_base64") or ""), validate=True)
        except (ValueError, TypeError) as exc:
            raise _layout_error(
                "asset.data_base64 is invalid.", asset_id=asset.get("id"), phase="verify"
            ) from exc
        if not data or content_sha256(data).hexdigest() != sha256:
            raise _layout_error(
                "Asset content does not match its SHA-256.",
                asset_id=asset.get("id"),
                phase="verify",
            )
        if asset_dir is not None:
            file_name = safe_asset_name(
                str(asset.get("file_name") or asset.get("id") or "asset")
            )
            try:
                asset_ref = AssetStore(asset_dir).write_content_addressed_bytes(
                    Path("office") / f"{sha256[:16]}_{file_name}", data
                )
            except (OSError, ValueError) as exc:
                raise _layout_error(
                    "Unable to publish Office asset.",
                    asset_id=asset.get("id"),
                    phase="publish",
                    error=str(exc),
                ) from exc
    metadata.update(
        {
            "id": str(asset.get("id") or ""),
            "mime_type": str(asset.get("mime_type") or "application/octet-stream"),
            "sha256": sha256,
            "source_ref": str(asset.get("source_ref") or ""),
            "alt_text": asset.get("alt_text"),
            "asset_ref": asset_ref,
        }
    )
    document.metadata.setdefault("office_assets", []).append(metadata)


def _image_at(
    page: PageIR,
    asset: dict[str, Any],
    occurrence: str,
    *,
    alt_text: Any,
    placement: dict[str, Any],
    bbox: tuple[float, float, float, float] | None = None,
    confidence: Confidence = Confidence.HIGH,
) -> None:
    if not asset["asset_ref"]:
        return
    page.images.append(
        ImageIR(
            id=f"{occurrence}_{asset['id']}",
            page_number=page.page_number,
            bbox=bbox,
            asset_ref=asset["asset_ref"],
            caption=str(alt_text) if alt_text else None,
            confidence=confidence,
            metadata={
                **placement,
                "office_asset_id": asset["id"],
                "mime_type": asset["mime_type"],
                "sha256": asset["sha256"],
                "source_ref": asset["source_ref"],
                "citation_geometry": "visual" if bbox is not None else "structural",
            },
        )
    )


def _attach_images(document: DocumentIR) -> None:
    assets = {asset["id"]: asset for asset in document.metadata.get("office_assets", [])}
    for page in document.pages:
        for block in page.blocks:
            placements = {
                image["asset_id"]: image
                for image in block.metadata.get("images", [])
                if "asset_id" in image
            }
            for asset_id in dict.fromkeys(block.metadata.get("asset_ids", [])):
                asset = assets.get(asset_id)
                if asset is not None:
                    image = placements.get(asset_id, {})
                    _image_at(
                        page, asset, block.id,
                        alt_text=image.get("alt_text", block.metadata.get("alt_text")),
                        placement={**image, "source_block_id": block.id, "source_refs": block.source_refs},
                        bbox=block.bbox,
                        confidence=block.confidence,
                    )
        for index, anchor in enumerate(page.metadata.get("images", []), 1):
            asset = assets.get(anchor.get("asset_id"))
            if asset is not None:
                _image_at(
                    page, asset, f"{page.id}_image_{index}",
                    alt_text=anchor.get("alt_text"), placement={"anchor": anchor},
                )


def _math_blocks(page: PageIR, document: DocumentIR, options: ParseOptions) -> None:
    """Project one searchable view per occurrence without changing the host text."""
    equations = _sequence(page.metadata.get("office_math", []), "office_math")
    if not equations:
        return
    hosts = {b.id: b for b in page.blocks}
    for b in page.blocks:
        for cell in b.metadata.get("cells", []):
            for paragraph in cell.get("paragraphs", []):
                hosts[paragraph["id"]] = b
    seen: set[str] = set()
    limit = int(options.metadata.get("_math_max_chars", 1200))
    for item in equations:
        item = _mapping(item, "office_math.item")
        anchor = _mapping(item.get("anchor"), "office_math.anchor")
        key = item.get("id")
        if not isinstance(key, str) or not key or key in seen:
            raise _layout_error("Missing or repeated Office Math identifier.")
        seen.add(key)
        if item.get("display") == "cell" and options.metadata.get("formula_mode") == "cached_value":
            raise _layout_error("Unexpected cell formula in cached-only output.")
        if item.get("status") not in {"converted", "fallback"}:
            continue
        tex = item.get("latex")
        if not isinstance(tex, str) or not tex:
            raise _layout_error("Converted equation lacks LaTeX.")
        host = hosts.get(anchor.get("block_id"))
        ref = {field: item[field] for field in ("id", "source_ref", "locator", "anchor", "status")}
        if host:
            host.metadata.setdefault("office_math_refs", []).append(ref)
        original = item.get("original") or ""
        body = "\n".join(dict.fromkeys(x for x in (tex, original) if x))
        if len(body) > limit:
            document.metadata["warnings"].append({"code": "MATH_INDEX_LIMIT", "id": key, "source_ref": ref["source_ref"]})
            continue
        meta = {"office_math_refs": [ref], "office_math_view": True}
        if item["display"] == "cell":
            meta["office_cell_refs"] = [{"worksheet": page.metadata["label"], "address": anchor["address"], "source_ref": ref["source_ref"]}]
        elif host and host.text and "start" in anchor and not anchor.get("table_id"):
            text = host.text.raw_text
            left = text[max(0, anchor["start"] - 36):anchor["start"]]
            right = text[anchor["end"]:anchor["end"] + 36]
            snippet = (left + " … " + right).strip()
            if (left or right) and len(body) + 1 + len(snippet) <= limit:
                body += "\n" + snippet
        page.blocks.append(BlockIR(
            id=key, type=BlockType.TEXT, page_number=page.page_number,
            text=TextContent(body), bbox=host.bbox if host else None,
            source_refs=[ref["source_ref"]], order_index=len(page.blocks) + 1,
            confidence=host.confidence if host else Confidence.UNKNOWN, metadata=meta,
        ))


class RustOfficeAdapter(ParserAdapter):
    """Map versioned rust_office events into Documa's existing IR."""

    name = "rust_office"

    def parse(
        self, source: str | Path, options: ParseOptions | None = None
    ) -> DocumentIR:
        options = options or ParseOptions()
        source_path = Path(source)
        rust_office, package_version = _load_rust_office()
        rust_options = {
            "extract_images": options.extract_images,
            "include_hidden": bool(options.metadata.get("include_hidden", False)),
            "revision_mode": str(options.metadata.get("revision_mode", "final")),
            "formula_mode": str(
                options.metadata.get("formula_mode", "formula_and_cached_value")
            ),
            "external_links": "metadata_only",
        }
        for key in ("asset_mode", "sheets", "cell_range", "batch_rows", "sparse", "limits", "external_links"):
            if key in options.metadata:
                rust_options[key] = options.metadata[key]
        output = options.metadata.get("math_output", "off")
        mode = options.metadata.get("math_mode", "faithful")
        if output != "off" or mode != "faithful":
            features = rust_office.capabilities().get("office_math") or {}
            if (output not in features.get("outputs", ()) or mode not in features.get("modes", ())
                    or source_path.suffix[1:].lower() not in features.get("hosts", ())):
                raise DocumaError(DocumaErrorDetail(
                    code="RUST_OFFICE_MATH_UNAVAILABLE",
                    message="Requested math extraction is unavailable. Install a compatible binding or select math_output=off.",
                    recoverable=True,
                ))
            rust_options.update(math_output=output, math_mode=mode)
        try:
            stream = rust_office.open(source_path, rust_options)
        except Exception as exc:
            raise _native_error(exc, source_path) from exc

        document: DocumentIR | None = None
        coordinate_space = ""
        terminal_seen = False
        try:
            for raw_event in stream:
                event = _mapping(raw_event, "event")
                event_type = str(event.get("event") or "")
                if event_type == "document_start":
                    if document is not None:
                        raise _layout_error(
                            "document_start was emitted more than once."
                        )
                    if int(event.get("schema_version") or 0) != 1:
                        raise _layout_error(
                            "Unsupported Office Layout schema version.",
                            schema_version=event.get("schema_version"),
                        )
                    coordinate_space = str(event.get("coordinate_space") or "")
                    source_hash = str(event.get("source_hash") or "")
                    document = DocumentIR(
                        id=f"doc_office_{source_hash[:16]}",
                        source_name=str(source_path),
                        parser=self.name,
                        producer_version=package_version,
                        adapter_version=EXPECTED_LAYOUT_CONTRACT,
                        metadata={
                            "adapter": self.name,
                            "format": str(event.get("format") or ""),
                            "office_binding_version": package_version,
                            "coordinate_space": coordinate_space,
                            "languages": list(options.languages),
                            "source_hash": source_hash,
                            "warnings": list(event.get("warnings") or []),
                            "office_layout_metadata": dict(event.get("metadata") or {}),
                        },
                    )
                elif event_type == "unit":
                    if document is None:
                        raise _layout_error("unit was emitted before document_start.")
                    page, tables = _page(event.get("unit"), coordinate_space)
                    if output != "off":
                        _math_blocks(page, document, options)
                    document.pages.append(page)
                    document.tables.extend(tables)
                elif event_type == "asset":
                    if document is None:
                        raise _layout_error("asset was emitted before document_start.")
                    _asset(
                        event.get("asset"), document, options.asset_dir,
                        metadata_only=rust_options.get("asset_mode") == "metadata",
                    )
                elif event_type == "document_end":
                    terminal_seen = event.get("status") == "ok"
                else:
                    raise _layout_error(
                        "Unknown Office Layout event.", event_type=event_type
                    )
        except DocumaError:
            raise
        except Exception as exc:
            raise _layout_error(
                "Unable to map Office Layout events into Documa IR.",
                source=str(source_path),
                error=str(exc),
            ) from exc

        if document is None or not terminal_seen:
            raise _layout_error(
                "The Office Layout stream ended without a successful terminal event."
            )
        _attach_images(document)
        document.metadata.setdefault(
            "office_provider",
            {"requested": "rust", "actual": "rust", "fallback": False},
        )
        return document


__all__ = [
    "EXPECTED_LAYOUT_CONTRACT",
    "EXPECTED_PACKAGE_VERSION",
    "RustOfficeAdapter",
    "_FALLBACK_CODES",
]

"""Source-format adapter registry."""

from __future__ import annotations

import json
import os
import re
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from typing import Callable

from documa.adapters._lazy import load_adapter_class
from documa.adapters.base import (
    ADAPTER_API_VERSION,
    AdapterSpec,
    ParseOptions,
    ParserAdapter,
)
from documa.core.errors import DocumaError, DocumaErrorDetail

_MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdp", ".txt"}
_DOCX_SUFFIXES = {".docx"}
_PPTX_SUFFIXES = {".pptx"}
_RUST_OFFICE_SUFFIXES = {".docx", ".xls", ".xlsx", ".pptx"}
_LEGACY_OFFICE_SUFFIXES = {".doc", ".ppt"}
_MACRO_OFFICE_SUFFIXES = {".docm", ".xlsm", ".pptm"}
_HTML_SUFFIXES = {".html", ".htm", ".xhtml"}
_EMAIL_SUFFIXES = {".eml", ".msg"}
_IPYNB_SUFFIXES = {".ipynb"}


class RustFirstPdfAdapter(ParserAdapter):
    """Prefer Rust extraction and make a recoverable PyMuPDF fallback visible."""

    name = "rust_pdf_first"

    def parse(self, source: str | Path, options: ParseOptions | None = None):
        try:
            document = load_adapter_class("RustPdfAdapter")().parse(source, options)
        except DocumaError as exc:
            if not exc.detail.recoverable:
                raise
            document = load_adapter_class("PyMuPDFAdapter")().parse(source, options)
            document.metadata["pdf_provider"] = {
                "requested": "rust",
                "actual": "pymupdf",
                "fallback": True,
                "reason_code": exc.detail.code,
                "reason": exc.detail.message,
            }
            return document
        document.metadata["pdf_provider"] = {
            "requested": "rust",
            "actual": "rust",
            "fallback": False,
        }
        return document


class PythonOfficeAdapter(ParserAdapter):
    """Run only the existing Python DOCX/PPTX adapter."""

    name = "python_office"

    def __init__(self, requested: str = "python"):
        self.requested = requested

    def parse(self, source: str | Path, options: ParseOptions | None = None):
        suffix = Path(source).suffix.casefold()
        if suffix == ".docx":
            document = load_adapter_class("DocxAdapter")().parse(source, options)
            actual = "python_docx"
        elif suffix == ".pptx":
            document = load_adapter_class("PptxAdapter")().parse(source, options)
            actual = "python_pptx"
        else:
            raise DocumaError(
                DocumaErrorDetail(
                    code="OFFICE_PROVIDER_CAPABILITY_UNAVAILABLE",
                    message=f"The Python Office provider does not support {suffix or '(no suffix)'}.",
                    recoverable=False,
                    suggested_action="Use office_provider='rust' for .xls/.xlsx.",
                    context={"source": str(source), "suffix": suffix},
                )
            )
        document.metadata["office_provider"] = {
            "requested": self.requested,
            "actual": actual,
            "fallback": False,
        }
        return document


class RustFirstOfficeAdapter(ParserAdapter):
    """Prefer Rust and allow only capability/binding fallback for DOCX/PPTX."""

    name = "rust_office_first"

    def __init__(self, requested: str = "auto"):
        self.requested = requested

    def parse(self, source: str | Path, options: ParseOptions | None = None):
        suffix = Path(source).suffix.casefold()
        try:
            document = load_adapter_class("RustOfficeAdapter")().parse(source, options)
        except DocumaError as exc:
            from documa.adapters.rust_office_adapter import _FALLBACK_CODES

            if (
                suffix not in {".docx", ".pptx"}
                or (options is not None and options.metadata.get("math_output", "off") != "off")
                or exc.detail.code not in _FALLBACK_CODES
            ):
                raise
            document = PythonOfficeAdapter(requested=self.requested).parse(
                source, options
            )
            document.metadata["office_provider"] = {
                "requested": self.requested,
                "actual": "python_docx" if suffix == ".docx" else "python_pptx",
                "fallback": True,
                "reason_code": exc.detail.code,
                "reason": exc.detail.message,
            }
            return document
        document.metadata["office_provider"] = {
            "requested": self.requested,
            "actual": "rust",
            "fallback": False,
        }
        return document


class UnsupportedLegacyOfficeAdapter(ParserAdapter):
    name = "legacy_office_unsupported"

    def parse(self, source: str | Path, options: ParseOptions | None = None):
        raise DocumaError(
            DocumaErrorDetail(
                code="LEGACY_OFFICE_NOT_SUPPORTED",
                message=f"Legacy Word/PowerPoint format is not supported: {source}",
                recoverable=False,
                suggested_action="Convert the file to .docx or .pptx.",
                context={
                    "source": str(source),
                    "suffix": Path(source).suffix.casefold(),
                },
            )
        )


class UnsupportedMacroOfficeAdapter(ParserAdapter):
    name = "macro_office_unsupported"

    def parse(self, source: str | Path, options: ParseOptions | None = None):
        raise DocumaError(
            DocumaErrorDetail(
                code="MACRO_ENABLED_OFFICE_NOT_SUPPORTED",
                message=f"Macro-enabled Office format is not supported: {source}",
                recoverable=False,
                suggested_action="Save a macro-free .docx, .xlsx, or .pptx copy.",
                context={
                    "source": str(source),
                    "suffix": Path(source).suffix.casefold(),
                },
            )
        )


def _builtin(
    identifier: str,
    suffixes: tuple[str, ...],
    media_types: tuple[str, ...],
    provider: str,
    factory: str | Callable[[], ParserAdapter],
    *,
    capability: str,
) -> AdapterSpec:
    if isinstance(factory, str):
        name = factory

        def load() -> ParserAdapter:
            return load_adapter_class(name)()

        factory = load
    return AdapterSpec(
        identifier,
        ADAPTER_API_VERSION,
        frozenset({"parse", capability}),
        suffixes,
        media_types,
        provider,
        0,
        factory,
    )


_PDF = ("application/pdf",)
_WORD = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document",)
_SLIDES = ("application/vnd.openxmlformats-officedocument.presentationml.presentation",)
_SHEETS = (
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)
_OFFICE = (*_WORD, *_SLIDES, *_SHEETS)
_BUILTINS = (
    _builtin(
        "markdown",
        tuple(sorted(_MARKDOWN_SUFFIXES)),
        ("text/markdown", "text/plain"),
        "builtin",
        "MarkdownAdapter",
        capability="text",
    ),
    _builtin(
        "pdf_auto", (".pdf",), _PDF, "auto", RustFirstPdfAdapter, capability="pdf"
    ),
    _builtin("pdf_rust", (".pdf",), _PDF, "rust", "RustPdfAdapter", capability="pdf"),
    _builtin(
        "pdf_pymupdf", (".pdf",), _PDF, "pymupdf", "PyMuPDFAdapter", capability="pdf"
    ),
    _builtin(
        "office_legacy",
        tuple(sorted(_LEGACY_OFFICE_SUFFIXES)),
        (),
        "builtin",
        UnsupportedLegacyOfficeAdapter,
        capability="unsupported",
    ),
    _builtin(
        "office_macro",
        tuple(sorted(_MACRO_OFFICE_SUFFIXES)),
        (),
        "builtin",
        UnsupportedMacroOfficeAdapter,
        capability="unsupported",
    ),
    _builtin(
        "office_auto",
        tuple(sorted(_RUST_OFFICE_SUFFIXES)),
        _OFFICE,
        "auto",
        RustFirstOfficeAdapter,
        capability="office",
    ),
    _builtin(
        "office_rust",
        tuple(sorted(_RUST_OFFICE_SUFFIXES)),
        _OFFICE,
        "rust",
        "RustOfficeAdapter",
        capability="office",
    ),
    _builtin(
        "office_python",
        tuple(sorted(_DOCX_SUFFIXES | _PPTX_SUFFIXES)),
        (*_WORD, *_SLIDES),
        "python",
        PythonOfficeAdapter,
        capability="office",
    ),
    _builtin(
        "html",
        tuple(sorted(_HTML_SUFFIXES)),
        ("text/html", "application/xhtml+xml"),
        "builtin",
        "HtmlAdapter",
        capability="text",
    ),
    _builtin(
        "email",
        tuple(sorted(_EMAIL_SUFFIXES)),
        ("message/rfc822", "application/vnd.ms-outlook"),
        "builtin",
        "EmailAdapter",
        capability="email",
    ),
    _builtin(
        "notebook",
        tuple(sorted(_IPYNB_SUFFIXES)),
        ("application/x-ipynb+json",),
        "builtin",
        "IpynbAdapter",
        capability="notebook",
    ),
)
_ENTRY_GROUP = "documa.source_adapters"
_ADAPTER_ALLOWLIST = "DOCUMA_SOURCE_ADAPTERS"
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


def _error(code: str, message: str, **context) -> DocumaError:
    return DocumaError(DocumaErrorDetail(code, message, context=context or None))


def _allowed_entry_points() -> tuple[tuple[str, str], ...]:
    raw = os.environ.get(_ADAPTER_ALLOWLIST)
    if not raw:
        return ()
    try:
        entries = json.loads(raw)
        if not isinstance(entries, list):
            raise ValueError
        result = []
        for item in entries:
            if not isinstance(item, dict) or item.keys() != {
                "distribution",
                "entry_point",
            }:
                raise ValueError
            name, entry = item["distribution"], item["entry_point"]
            if not all(
                isinstance(value, str) and _NAME.fullmatch(value)
                for value in (name, entry)
            ):
                raise ValueError
            result.append((re.sub(r"[-_.]+", "-", name).casefold(), entry))
        return tuple(dict.fromkeys(result))
    except ValueError:
        raise _error(
            "ADAPTER_ALLOWLIST_INVALID",
            f"{_ADAPTER_ALLOWLIST} must be a JSON array of distribution and entry_point names.",
        ) from None


def _external_specs() -> tuple[AdapterSpec, ...]:
    seen = {spec.id for spec in _BUILTINS}
    approved = []
    for name, entry_name in _allowed_entry_points():
        try:
            package = distribution(name)
        except PackageNotFoundError:
            raise _error(
                "ADAPTER_DISTRIBUTION_NOT_FOUND",
                f"Approved adapter distribution is not installed: {name}.",
            ) from None
        entries = [
            entry
            for entry in package.entry_points
            if entry.group == _ENTRY_GROUP and entry.name == entry_name
        ]
        if len(entries) != 1:
            raise _error(
                "ADAPTER_ENTRY_POINT_INVALID",
                f"Expected one {_ENTRY_GROUP} entry {entry_name!r} in {name!r}.",
            )
        try:
            spec = entries[0].load()
        except Exception as exc:
            raise _error(
                "ADAPTER_ENTRY_POINT_FAILED",
                f"Failed to load approved adapter declaration {entry_name!r} from {name!r}.",
            ) from exc
        valid = (
            isinstance(spec, AdapterSpec)
            and isinstance(spec.id, str)
            and _NAME.fullmatch(spec.id)
            and callable(spec.factory)
            and type(spec.priority) is int
            and isinstance(spec.suffixes, tuple)
            and all(
                isinstance(value, str) and value.startswith(".") and len(value) > 1
                for value in spec.suffixes
            )
            and isinstance(spec.media_types, tuple)
            and all(
                isinstance(value, str) and "/" in value for value in spec.media_types
            )
        )
        if not valid:
            raise _error(
                "ADAPTER_SPEC_INVALID",
                f"Entry point {entry_name!r} must expose a valid AdapterSpec.",
            )
        if type(spec.api_version) is not int or spec.api_version != ADAPTER_API_VERSION:
            raise _error(
                "ADAPTER_API_VERSION_UNSUPPORTED",
                f"Adapter {spec.id!r} does not support API version {ADAPTER_API_VERSION}.",
            )
        if spec.id in seen:
            raise _error("ADAPTER_ID_DUPLICATE", f"Duplicate adapter id: {spec.id!r}.")
        seen.add(spec.id)
        approved.append(spec)
    return tuple(approved)


def _create_external(spec: AdapterSpec) -> ParserAdapter:
    try:
        adapter = spec.factory()
        if not isinstance(adapter, ParserAdapter):
            raise TypeError("Factory must create a ParserAdapter.")
        return adapter
    except Exception as exc:
        raise _error(
            "ADAPTER_FACTORY_FAILED", f"Failed to create approved adapter {spec.id!r}."
        ) from exc


def _select_external(
    path: Path, media_type: str, adapter_id: str | None
) -> ParserAdapter | None:
    specifications = _external_specs()
    if adapter_id is not None:
        exact = next((spec for spec in specifications if spec.id == adapter_id), None)
        if exact is None:
            raise _error(
                "ADAPTER_ID_NOT_ALLOWED", f"Adapter {adapter_id!r} is not approved."
            )
        specifications = (exact,)
    ranked = []
    for spec in specifications:
        mime_match = bool(media_type) and media_type in {
            value.casefold() for value in spec.media_types
        }
        suffix_length = max(
            (
                len(suffix)
                for suffix in spec.suffixes
                if path.name.casefold().endswith(suffix.casefold())
            ),
            default=0,
        )
        if mime_match or suffix_length:
            ranked.append(((mime_match, suffix_length, spec.priority), spec))
    if not ranked:
        if adapter_id is not None:
            raise _error(
                "ADAPTER_FORMAT_MISMATCH",
                f"Approved adapter {adapter_id!r} does not support this source.",
            )
        return None
    priority = max(item[0] for item in ranked)
    winners = [spec for rank, spec in ranked if rank == priority]
    if len(winners) != 1:
        raise _error(
            "ADAPTER_SELECTION_AMBIGUOUS",
            f"Matches have the same priority: {', '.join(sorted(spec.id for spec in winners))}.",
        )
    return _create_external(winners[0])


def _provider_for_builtin(
    candidates: list[AdapterSpec],
    path: Path,
    pdf_provider: str | None,
    office_provider: str | None,
) -> str:
    if "pdf" in candidates[0].capabilities:
        provider = (pdf_provider or "auto").casefold()
        provider_name = {
            "rust-first": "auto",
            "rust_first": "auto",
            "rust_pdf": "rust",
        }.get(provider, provider)
        if provider_name in {"auto", "rust", "pymupdf"}:
            return provider_name
        raise DocumaError(
            DocumaErrorDetail(
                "INVALID_PDF_PROVIDER",
                f"Unsupported PDF provider: {provider}",
                recoverable=True,
                suggested_action="Use 'auto', 'rust', or 'pymupdf'.",
                context={"provider": provider, "source": str(path)},
            )
        )
    if "office" in candidates[0].capabilities:
        provider = (office_provider or "auto").casefold()
        if provider in {"auto", "rust"} or (
            provider == "python"
            and any(spec.provider == "python" for spec in candidates)
        ):
            return provider
        if provider == "python":
            raise DocumaError(
                DocumaErrorDetail(
                    "OFFICE_PROVIDER_CAPABILITY_UNAVAILABLE",
                    f"The Python Office provider does not support {path.suffix.lower()}.",
                    suggested_action="Use office_provider='rust' for .xls/.xlsx.",
                    context={"provider": provider, "source": str(path)},
                )
            )
        raise DocumaError(
            DocumaErrorDetail(
                "INVALID_OFFICE_PROVIDER",
                f"Unsupported Office provider: {provider}",
                recoverable=True,
                suggested_action="Use 'auto', 'rust', or 'python'.",
                context={"provider": provider, "source": str(path)},
            )
        )
    return "builtin"


def adapter_for_source(
    source: str | Path,
    *,
    pdf_provider: str | None = None,
    office_provider: str | None = None,
    media_type: str | None = None,
    adapter_id: str | None = None,
) -> ParserAdapter:
    path = Path(source)
    suffix = path.suffix.casefold()
    mime = (media_type or "").split(";", 1)[0].strip().casefold()
    # Established suffix and provider policy always gets first refusal.
    builtin = [spec for spec in _BUILTINS if suffix in spec.suffixes]
    if not builtin and mime:
        builtin = [spec for spec in _BUILTINS if mime in spec.media_types]
    if builtin:
        provider = _provider_for_builtin(builtin, path, pdf_provider, office_provider)
        (chosen,) = (spec for spec in builtin if spec.provider == provider)
        if adapter_id is not None and adapter_id != chosen.id:
            raise _error(
                "ADAPTER_OVERRIDE_FORBIDDEN",
                f"Adapter {adapter_id!r} cannot override built-in adapter {chosen.id!r}.",
            )
        return chosen.factory()
    external = _select_external(path, mime, adapter_id)
    if external is not None:
        return external
    raise DocumaError(
        DocumaErrorDetail(
            "UNSUPPORTED_DOCUMENT_FORMAT",
            f"Unsupported document format: {path.suffix or '(no suffix)'}",
            recoverable=True,
            suggested_action=(
                "Use one of: .pdf, .md, .markdown, .mdp, .txt, .doc, .docx, .xls, "
                ".xlsx, .ppt, .pptx, .html, .htm, .xhtml, .eml, .msg, .ipynb."
            ),
            context={"source": str(path), "suffix": path.suffix},
        )
    )


def __getattr__(name: str):
    return load_adapter_class(name)

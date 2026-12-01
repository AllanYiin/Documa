"""Typed metadata predicates and paging identity shared by document searches."""

from __future__ import annotations

import base64
import binascii
import json
import math
from dataclasses import dataclass
from typing import Any

from documa.core.doc_regions import DOC_REGION_MULTIPLIERS
from documa.core.evidence import sha256_digest
from documa.core.ir import DocumentBlockType
from documa.core.language import LANGUAGE_TAG_PATTERN


BLOCK_TYPES = tuple(sorted(item.value for item in DocumentBlockType))
DOC_REGIONS = tuple(sorted({"body", "appendix", *DOC_REGION_MULTIPLIERS}))
_FILTER_FIELDS = {
    "page",
    "block_type",
    "doc_region",
    "min_confidence",
    "language",
    "ocr",
}


class SearchFilterError(ValueError):
    def __init__(self, message: str, *, code: str = "SEARCH_FILTERS_INVALID"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class PageRange:
    minimum: int | None
    maximum: int | None

    def contains(self, page: int) -> bool:
        return (self.minimum is None or page >= self.minimum) and (
            self.maximum is None or page <= self.maximum
        )


@dataclass(frozen=True, slots=True)
class BlockMetadata:
    pages: tuple[int, ...]
    block_type: str
    doc_region: str
    confidence: float | None
    languages: tuple[str, ...]
    ocr: bool | None


@dataclass(frozen=True, slots=True)
class SearchFilters:
    page: PageRange | None = None
    block_types: tuple[str, ...] = ()
    doc_regions: tuple[str, ...] = ()
    min_confidence: float | None = None
    languages: tuple[str, ...] = ()
    ocr: bool | None = None

    def matches(self, metadata: BlockMetadata) -> bool:
        return (
            (
                self.page is None
                or any(self.page.contains(page) for page in metadata.pages)
            )
            and (not self.block_types or metadata.block_type in self.block_types)
            and (not self.doc_regions or metadata.doc_region in self.doc_regions)
            and (
                self.min_confidence is None
                or (
                    metadata.confidence is not None
                    and metadata.confidence >= self.min_confidence
                )
            )
            and (
                not self.languages
                or any(language in self.languages for language in metadata.languages)
            )
            and (self.ocr is None or metadata.ocr is self.ocr)
        )

    def canonical(self) -> dict[str, Any]:
        return {
            "page": [self.page.minimum, self.page.maximum] if self.page else None,
            "block_type": self.block_types,
            "doc_region": self.doc_regions,
            "min_confidence": self.min_confidence,
            "language": self.languages,
            "ocr": self.ocr,
        }


def language_tag(value: object) -> str | None:
    if isinstance(value, str):
        name = value.replace("_", "-").casefold()
        if name != "auto" and LANGUAGE_TAG_PATTERN.fullmatch(name):
            return name
    return None


def _choices(
    data: dict[str, Any], name: str, allowed: tuple[str, ...] | None = None
) -> tuple[str, ...]:
    if name not in data:
        return ()
    values = data[name]
    if not isinstance(values, list) or not values:
        raise SearchFilterError(f"{name} must be a non-empty array.")
    normalized = set()
    for value in values:
        if allowed is not None:
            if not isinstance(value, str) or value not in allowed:
                raise SearchFilterError(
                    f"{name} must use one of: {', '.join(allowed)}."
                )
            normalized.add(value)
        else:
            tag = language_tag(value)
            if tag is None:
                raise SearchFilterError("language must contain valid language tags.")
            normalized.add(tag)
    return tuple(sorted(normalized))


def _page_range(value: object) -> PageRange:
    if not isinstance(value, dict) or not value or value.keys() - {"min", "max"}:
        raise SearchFilterError("page must contain min, max, or both.")
    supplied = {key: limit for key, limit in value.items() if limit is not None}
    if not supplied:
        raise SearchFilterError("page must contain at least one non-null bound.")
    for limit in supplied.values():
        if type(limit) is not int or limit < 1:
            raise SearchFilterError("page bounds must be integers greater than zero.")
    minimum, maximum = value.get("min"), value.get("max")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise SearchFilterError("page min cannot exceed page max.")
    return PageRange(minimum, maximum)


def parse_search_filters(value: object) -> SearchFilters | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise SearchFilterError("filters must be an object or null.")
    if not value:
        return None
    if value.keys() - _FILTER_FIELDS:
        names = sorted(str(key) for key in value.keys() - _FILTER_FIELDS)
        raise SearchFilterError(f"Unknown filter keys: {', '.join(names)}.")
    # Null optional fields are equivalent to omission, including in strict tool calls.
    value = {key: item for key, item in value.items() if item is not None}
    if not value:
        return None
    confidence = value.get("min_confidence")
    if "min_confidence" in value and (
        type(confidence) not in (int, float)
        or not 0 <= confidence <= 1
        or not math.isfinite(confidence)
    ):
        raise SearchFilterError(
            "min_confidence must be a finite number between 0 and 1."
        )
    ocr = value.get("ocr")
    if "ocr" in value and type(ocr) is not bool:
        raise SearchFilterError("ocr must be true or false.")
    return SearchFilters(
        page=_page_range(value["page"]) if "page" in value else None,
        block_types=_choices(value, "block_type", BLOCK_TYPES),
        doc_regions=_choices(value, "doc_region", DOC_REGIONS),
        min_confidence=float(confidence) if confidence is not None else None,
        languages=_choices(value, "language"),
        ocr=ocr,
    )


def paging_fingerprint(
    generation: str, filters: SearchFilters, query: dict[str, Any]
) -> str:
    payload = {"generation": generation, "filters": filters.canonical(), "query": query}
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256_digest(encoded)


def encode_search_cursor(fingerprint: str, offset: int) -> str:
    data = json.dumps([1, fingerprint, offset], separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(data).decode("ascii")


def decode_search_cursor(cursor: str, fingerprint: str) -> int:
    try:
        if not isinstance(cursor, str) or len(cursor) > 512:
            raise ValueError
        version, expected, offset = json.loads(
            base64.b64decode(cursor, altchars=b"-_", validate=True)
        )
        if (
            type(version) is not int
            or version != 1
            or expected != fingerprint
            or type(offset) is not int
            or offset < 0
        ):
            raise ValueError
        return offset
    except (ValueError, TypeError, UnicodeError, binascii.Error):
        raise SearchFilterError(
            "The search cursor is invalid or the query, filters, or index changed. Restart without the cursor.",
            code="SEARCH_CURSOR_INVALID",
        ) from None

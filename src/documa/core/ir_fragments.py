"""Lossless decomposition of plain JSON IR for independently readable storage."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable

_DOCUMENT_LISTS = ("pages", "tables", "images", "relations", "document_blocks", "chunks")
_PAGE_LISTS = ("blocks", "images")


def encode_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


def semantic_digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(encode_json(payload)).hexdigest()


@dataclass(frozen=True, slots=True)
class IRFragment:
    kind: str
    owner: int
    ordinal: int
    identity: str | None
    payload: bytes


def _identity(value: Any) -> str | None:
    if isinstance(value, dict) and isinstance(value.get("id"), str):
        return value["id"]
    return None


def fragment_ir(payload: dict[str, Any]) -> tuple[bytes, list[IRFragment]]:
    envelope = {**payload}
    lengths = {}
    fragments = []
    for name in _DOCUMENT_LISTS:
        if not isinstance(envelope.get(name), list):
            continue
        values = envelope.pop(name)
        lengths[name] = len(values)
        for ordinal, value in enumerate(values):
            record = value
            if name == "pages" and isinstance(value, dict):
                page = {**value}
                child_lengths = {}
                for key in _PAGE_LISTS:
                    if isinstance(page.get(key), list):
                        children = page.pop(key)
                        child_lengths[key] = len(children)
                        fragments.extend(
                            IRFragment(f"page_{key}", ordinal, index, _identity(child), encode_json(child))
                            for index, child in enumerate(children)
                        )
                record = [page, child_lengths]
            elif name == "pages":
                record = [value, None]
            fragments.append(IRFragment(name, -1, ordinal, _identity(value), encode_json(record)))
    return encode_json([envelope, lengths]), fragments


def _array(records: dict[int, Any], length: int) -> list[Any]:
    if len(records) != length or any(index not in records for index in range(length)):
        raise ValueError("IR fragment ordinals differ from the stored manifest")
    return [records[index] for index in range(length)]


def assemble_ir(envelope: bytes, fragments: Iterable[IRFragment]) -> dict[str, Any]:
    document, lengths = json.loads(envelope)
    records: dict[tuple[str, int], dict[int, Any]] = {}
    for part in fragments:
        group = records.setdefault((part.kind, part.owner), {})
        if part.ordinal in group:
            raise ValueError("Duplicate IR fragment ordinal")
        group[part.ordinal] = json.loads(part.payload)
    for name, length in lengths.items():
        values = _array(records.pop((name, -1), {}), length)
        if name == "pages":
            for ordinal, value in enumerate(values):
                page, child_lengths = value
                for child, count in (child_lengths or {}).items():
                    page[child] = _array(records.pop((f"page_{child}", ordinal), {}), count)
                values[ordinal] = page
        document[name] = values
    if records:
        raise ValueError("Unexpected IR fragments outside the stored manifest")
    return document

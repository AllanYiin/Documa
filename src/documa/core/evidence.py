"""Shared evidence receipt, canonical manifest, and verification semantics."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Literal, Mapping, TypedDict


VerificationState = Literal["fresh", "stale", "unknown", "missing"]
_DIGEST = re.compile(r"(?:sha256:)?([0-9a-fA-F]{64})")


class EvidenceReceipt(TypedDict):
    receipt_version: int
    source_kind: str
    source_id: str
    evidence_id: str
    locator: dict[str, Any]
    source_digest: str | None
    observed_source_digest: str | None
    content_digest: str | None
    content_encoding: Literal["utf-8"]
    index_digest: str | None
    schema_version: str
    generated_at: str | None
    checked_at: str
    verification_state: VerificationState
    stale_reason: str | None


def sha256_digest(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def normalize_digest(value: object) -> str | None:
    if isinstance(value, str) and (match := _DIGEST.fullmatch(value)):
        return f"sha256:{match[1].lower()}"
    return None


def canonical_index_digest(
    kind: str,
    schema_version: str,
    source_digests: Mapping[str, str],
    *,
    scope: Mapping[str, Any],
    configuration: Mapping[str, Any],
) -> str:
    """Hash stable manifest fields. Scope and source keys use logical, relative identifiers."""
    manifest = {
        "manifest_version": 1,
        "kind": kind,
        "schema_version": schema_version,
        "sources": dict(source_digests),
        "scope": dict(scope),
        "configuration": dict(configuration),
    }
    encoded = json.dumps(
        manifest,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return sha256_digest(encoded.encode("utf-8"))


def utc_timestamp() -> str:
    return (
        datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )


def make_evidence_receipt(
    *,
    source_kind: str,
    source_id: str,
    evidence_id: str,
    locator: dict[str, Any],
    source_digest: str | None,
    observed_source_digest: str | None,
    content_digest: str | None,
    index_digest: str | None,
    schema_version: str,
    generated_at: str | None = None,
    observed_index_digest: str | None = None,
    unavailable_reason: str | None = None,
    evidence_changed: bool = False,
) -> EvidenceReceipt:
    expected = normalize_digest(source_digest)
    observed = normalize_digest(observed_source_digest)
    content = normalize_digest(content_digest)
    index = normalize_digest(index_digest)
    current_index = normalize_digest(observed_index_digest)

    state: VerificationState = "fresh"
    reason = None
    if unavailable_reason in {"source_missing", "evidence_missing"}:
        state, reason = "missing", unavailable_reason
    elif expected and observed and expected != observed:
        state, reason = "stale", "source_changed"
    elif evidence_changed:
        state, reason = "stale", "evidence_changed"
    elif index and current_index and index != current_index:
        state, reason = "stale", "index_changed"
    elif unavailable_reason or not all((expected, observed, content, index)):
        state = "unknown"
        reason = unavailable_reason or (
            "snapshot_unavailable"
            if not (expected and index)
            else "verification_unavailable"
        )

    return {
        "receipt_version": 1,
        "source_kind": source_kind,
        "source_id": source_id,
        "evidence_id": evidence_id,
        "locator": locator,
        "source_digest": expected,
        "observed_source_digest": observed,
        "content_digest": content,
        "content_encoding": "utf-8",
        "index_digest": index,
        "schema_version": schema_version,
        "generated_at": generated_at,
        "checked_at": utc_timestamp(),
        "verification_state": state,
        "stale_reason": reason,
    }

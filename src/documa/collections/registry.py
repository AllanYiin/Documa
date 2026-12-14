"""Document registry: content-hash document_id index over a local store directory.

A thin JSON index (``<store_dir>/registry.json``) mapping stable document_ids
to stored IR paths. The ``documents/`` directory is the source of truth: each
ingested document also carries its own ``ingest.json`` entry, so the index can
always be rebuilt from disk (``rebuild_index``).

Concurrency: every read-modify-write of the index runs under a cross-process
file lock (``<store_dir>/registry.lock``); expensive parse/pipeline work stays
outside the lock. Plain reads need no lock because writes are atomic
(tmp-then-replace). The store_dir should live on a local disk - file locks on
network shares (NFS/SMB) have weaker semantics.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from filelock import FileLock, Timeout

REGISTRY_VERSION = "1"
DEFAULT_STORE_DIR = ".documa"
DOCUMENT_ID_PREFIX = "doc-"
LOCK_TIMEOUT_SECONDS = 5.0
STALE_LOCK_AGE_SECONDS = 600.0

ToolPayload = dict[str, Any]


def _lock_path(store_dir: Path) -> Path:
    return store_dir / "registry.lock"


def _registry_write_lock(store_dir: Path, timeout: float) -> FileLock:
    store_dir.mkdir(parents=True, exist_ok=True)
    return FileLock(str(_lock_path(store_dir)), timeout=timeout)


def _lock_timeout_payload(store_dir: Path) -> ToolPayload:
    return {
        "status": "error",
        "code": "LOCK_TIMEOUT",
        "message": (
            f"Could not acquire the registry write lock ({_lock_path(store_dir)}) - "
            "another process is probably writing. Retry, or run: documa doctor --store-dir "
            f"{store_dir} to check for a stale lock."
        ),
    }


def _registry_path(store_dir: Path) -> Path:
    return store_dir / "registry.json"


def _documents_dir(store_dir: Path) -> Path:
    return store_dir / "documents"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compute_content_hash(source: Path) -> str:
    digest = hashlib.sha256()
    with source.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def document_id_for_hash(content_hash: str) -> str:
    return DOCUMENT_ID_PREFIX + content_hash[:16]


def load_registry(store_dir: str | Path = DEFAULT_STORE_DIR) -> dict[str, Any] | ToolPayload:
    """Load the registry index; on corruption, back it up and report an error."""
    store = Path(store_dir)
    path = _registry_path(store)
    if not path.exists():
        return {"registry_version": REGISTRY_VERSION, "documents": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("documents"), list):
            raise ValueError("registry root must be an object with a 'documents' list")
        return data
    except (json.JSONDecodeError, ValueError) as exc:
        backup = path.with_name("registry.json.corrupted")
        shutil.copy2(path, backup)
        return {
            "status": "error",
            "code": "REGISTRY_CORRUPTED",
            "message": (
                f"Registry index is corrupted ({exc}). A backup was saved to {backup}. "
                "Run: documa ingest --rebuild-index"
            ),
            "backup_path": str(backup),
        }


def _save_registry(store_dir: Path, data: dict[str, Any]) -> None:
    from documa.storage.payloads import write_payload

    _registry_path(store_dir).parent.mkdir(parents=True, exist_ok=True)
    write_payload(_registry_path(store_dir), data)


def get_entry(store_dir: str | Path, document_id: str) -> dict[str, Any] | None:
    registry = load_registry(store_dir)
    if registry.get("code") == "REGISTRY_CORRUPTED":
        return None
    for entry in registry["documents"]:
        if entry.get("document_id") == document_id:
            return entry
    return None


def resolve_ir_path(store_dir: str | Path, document_id: str) -> Path | None:
    entry = get_entry(store_dir, document_id)
    if entry is None or (entry.get("office_variant") and entry.get("status") != "active"):
        return None
    return Path(store_dir) / Path(PurePosixPath(entry["ir_path"]))


def _find_active_by_hash(registry: dict[str, Any], content_hash: str, variant: str = "") -> dict[str, Any] | None:
    return next(
        (
            entry
            for entry in registry["documents"]
            if entry.get("content_hash") == content_hash and entry.get("status") == "active"
            and entry.get("office_variant", "") == variant
        ),
        None,
    )


def office_variant(content_hash: str, office_options: dict[str, Any] | None, lang: str, max_chars: int,
                   keyword_provider: str) -> str:
    variant = ""
    if office_options:
        from documa.adapters.rust_office_adapter import EXPECTED_PACKAGE_VERSION
        params = {"math_output": "off", "math_mode": "faithful", "formula_mode": "formula_and_cached_value",
                  "include_hidden": False, "revision_mode": "final", "sparse": False,
                  "batch_rows": 0, "cell_range": None, "sheets": [], "external_links": "metadata_only",
                  "asset_mode": "inline", "limits": {}}
        if not isinstance(office_options, dict) or set(office_options) - params.keys():
            raise ValueError("Invalid Office options.")
        params.update(office_options)
        settings = [content_hash, EXPECTED_PACKAGE_VERSION, "office-math-1", params, lang, max_chars, keyword_provider]
        variant = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    return variant


def ingest_document(
    source: str,
    store_dir: str | Path = DEFAULT_STORE_DIR,
    lang: str = "auto",
    max_chars: int = 1200,
    ocr: bool = False,
    pdf_provider: str = "auto",
    office_provider: str = "auto",
    keyword_provider: str = "lingxi",
    lock_timeout: float = LOCK_TIMEOUT_SECONDS,
    office_options: dict[str, Any] | None = None,
) -> ToolPayload:
    """Parse + process a document into the store and register a document_id.

    Locking protocol: a quick locked dedup check, then the expensive
    parse/pipeline OUTSIDE the registry lock, then a locked reload-recheck-commit.
    The content-addressed output has its own lock: identical ingests must not
    replace the same IR while another process is reading or publishing it.
    """
    source_path = Path(source)
    if not source_path.is_file():
        return {"status": "error", "code": "SOURCE_NOT_FOUND", "message": f"Source file not found: {source}"}

    store = Path(store_dir)
    content_hash = compute_content_hash(source_path)
    document_id = document_id_for_hash(content_hash)
    try:
        variant = office_variant(content_hash, office_options, lang, max_chars, keyword_provider)
    except (TypeError, ValueError) as exc:
        return {"status": "error", "code": "INVALID_OPTIONS", "message": str(exc)}
    locks = store / ".ingest-locks"
    locks.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(str(locks / f"{document_id}.lock"), timeout=lock_timeout):
            return _ingest_document_under_lock(
                source_path, store, content_hash, document_id, lang, max_chars, ocr, pdf_provider,
                office_provider, keyword_provider, lock_timeout, office_options, variant,
            )
    except Timeout:
        return {
            "status": "error", "code": "LOCK_TIMEOUT", "document_id": document_id,
            "message": "Another process is ingesting this document. Retry when that ingest finishes.",
        }


def _ingest_document_under_lock(
    source_path: Path, store: Path, content_hash: str, document_id: str, lang: str, max_chars: int,
    ocr: bool, pdf_provider: str, office_provider: str, keyword_provider: str, lock_timeout: float,
    office_options: dict[str, Any] | None = None, variant: str = "",
) -> ToolPayload:
    from documa.pipeline.document_processing import process_document


    try:
        with _registry_write_lock(store, lock_timeout):
            registry = load_registry(store)
            if registry.get("code") == "REGISTRY_CORRUPTED":
                return registry
            existing = _find_active_by_hash(registry, content_hash, variant)
            if existing is not None:
                return {
                    "status": "ok",
                    "document_id": existing["document_id"],
                    "deduplicated": True,
                    "ir_path": str(store / Path(PurePosixPath(existing["ir_path"]))),
                }
    except Timeout:
        return _lock_timeout_payload(store)

    # Privacy changes retire previous searchable versions before parsing.
    if office_options and office_options.get("formula_mode") == "cached_value":
        from documa.collections.sqlite_index import remove_document_index
        from documa.storage.payloads import write_payload
        try:
            with _registry_write_lock(store, lock_timeout):
                registry = load_registry(store)
                if registry.get("status") == "error":
                    return registry
                for prior in registry["documents"]:
                    if prior.get("status") != "active":
                        continue
                    if prior.get("content_hash") != content_hash and prior.get("source_path") != source_path.resolve().as_posix():
                        continue
                    removed = remove_document_index(store, prior["document_id"])
                    if removed.get("status") == "error":
                        return removed
                    prior["status"] = "superseded"
                    write_payload(_documents_dir(store) / prior["document_id"] / "ingest.json", prior)
                _save_registry(store, registry)
        except Timeout:
            return _lock_timeout_payload(store)
    if variant:
        document_id = document_id_for_hash(variant)
    # Expensive work happens unlocked.
    document_dir = _documents_dir(store) / document_id
    result = process_document(
        source=str(source_path),
        out=str(document_dir),
        lang=lang,
        max_chars=max_chars,
        ocr=ocr,
        pdf_provider=pdf_provider,
        office_provider=office_provider,
        keyword_provider=keyword_provider,
        **({"office_options": office_options} if office_options else {}),
    )
    if result.get("status") != "ok":
        return result

    ir_rel = PurePosixPath("documents") / document_id / "documa.ir.json"
    ir_payload = json.loads((store / Path(ir_rel)).read_text(encoding="utf-8"))
    entry = {
        "document_id": document_id,
        "source_path": str(source_path.resolve().as_posix()),
        "source_name": source_path.name,
        "content_hash": content_hash,
        "ir_path": str(ir_rel),
        **({"office_variant": variant} if variant else {}),
        "ir_document_id": ir_payload.get("id"),
        "ir_version": ir_payload.get("ir_version"),
        "producer_version": ir_payload.get("producer_version"),
        "ingested_at": _now_iso(),
        "status": "active",
        "superseded_by": None,
    }

    from documa.storage.payloads import write_payload

    try:
        with _registry_write_lock(store, lock_timeout):
            registry = load_registry(store)
            if registry.get("code") == "REGISTRY_CORRUPTED":
                return registry
            winner = _find_active_by_hash(registry, content_hash, variant)
            if winner is not None:  # another process committed while we parsed
                return {
                    "status": "ok",
                    "document_id": winner["document_id"],
                    "deduplicated": True,
                    "ir_path": str(store / Path(PurePosixPath(winner["ir_path"]))),
                }
            # Same source path re-ingested with new content supersedes the old entry.
            superseded_ids = []
            for old in registry["documents"]:
                if old.get("source_path") == entry["source_path"] and old.get("status") == "active":
                    old["status"] = "superseded"
                    old["superseded_by"] = document_id
                    superseded_ids.append(old["document_id"])
                    if variant or old.get("office_variant"):
                        write_payload(_documents_dir(store) / old["document_id"] / "ingest.json", old)
            registry["documents"] = [old for old in registry["documents"] if old.get("document_id") != document_id]
            registry["documents"].append(entry)
            # Per-document copy makes documents/ the source of truth for rebuilds.
            write_payload(document_dir / "ingest.json", entry)
            _save_registry(store, registry)
    except Timeout:
        return _lock_timeout_payload(store)

    return {
        "status": "ok",
        "document_id": document_id,
        "deduplicated": False,
        "superseded_document_ids": superseded_ids,
        "ir_path": str(store / Path(ir_rel)),
        "page_count": result.get("page_count"),
        "chunk_count": result.get("chunk_count"),
        "parser": result.get("parser"),
    }


def list_documents(store_dir: str | Path = DEFAULT_STORE_DIR) -> ToolPayload:
    registry = load_registry(store_dir)
    if registry.get("code") == "REGISTRY_CORRUPTED":
        return registry
    return {
        "status": "ok",
        "registry_version": registry.get("registry_version", REGISTRY_VERSION),
        "document_count": len(registry["documents"]),
        "documents": registry["documents"],
    }


def delete_document(
    document_id: str,
    store_dir: str | Path = DEFAULT_STORE_DIR,
    yes: bool = False,
    lock_timeout: float = LOCK_TIMEOUT_SECONDS,
) -> ToolPayload:
    store = Path(store_dir)
    try:
        with _registry_write_lock(store, lock_timeout):
            registry = load_registry(store)
            if registry.get("code") == "REGISTRY_CORRUPTED":
                return registry

            entry = next(
                (item for item in registry["documents"] if item.get("document_id") == document_id), None
            )
            if entry is None:
                return {
                    "status": "error",
                    "code": "DOCUMENT_ID_NOT_FOUND",
                    "message": f"No document with id {document_id!r} in registry.",
                }

            document_dir = _documents_dir(store) / document_id
            if not yes:
                return {
                    "status": "confirm_required",
                    "document_id": document_id,
                    "message": "Refusing to delete without --yes. Re-run with --yes to remove the paths below.",
                    "would_remove": [str(document_dir)],
                }

            if document_dir.exists():
                shutil.rmtree(document_dir)
            registry["documents"] = [
                item for item in registry["documents"] if item.get("document_id") != document_id
            ]
            _save_registry(store, registry)
            return {"status": "ok", "document_id": document_id, "removed": [str(document_dir)]}
    except Timeout:
        return _lock_timeout_payload(store)


def rebuild_index(
    store_dir: str | Path = DEFAULT_STORE_DIR, lock_timeout: float = LOCK_TIMEOUT_SECONDS
) -> ToolPayload:
    """Rebuild registry.json from the per-document ingest.json files (idempotent)."""
    store = Path(store_dir)
    try:
        with _registry_write_lock(store, lock_timeout):
            documents_dir = _documents_dir(store)
            entries: list[dict[str, Any]] = []
            skipped: list[str] = []
            if documents_dir.exists():
                for meta_path in sorted(documents_dir.glob("*/ingest.json")):
                    try:
                        entry = json.loads(meta_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        skipped.append(str(meta_path.parent.name))
                        continue
                    if isinstance(entry, dict) and entry.get("document_id"):
                        entries.append(entry)
                    else:
                        skipped.append(str(meta_path.parent.name))
            registry = {"registry_version": REGISTRY_VERSION, "documents": entries}
            _save_registry(store, registry)
            return {
                "status": "ok",
                "rebuilt": len(entries),
                "skipped": skipped,
                "registry_path": str(_registry_path(store)),
            }
    except Timeout:
        return _lock_timeout_payload(store)


def store_health(store_dir: str | Path = DEFAULT_STORE_DIR) -> ToolPayload:
    """Store health report: index integrity, entry/file consistency, lock state."""
    store = Path(store_dir)
    registry = load_registry(store)
    if registry.get("code") == "REGISTRY_CORRUPTED":
        return {
            "status": "error",
            "code": "REGISTRY_CORRUPTED",
            "store_dir": str(store),
            "message": registry.get("message"),
        }

    entries = registry["documents"]
    indexed_ids = {entry.get("document_id") for entry in entries}
    missing_ir = [
        entry["document_id"]
        for entry in entries
        if not (store / Path(PurePosixPath(entry.get("ir_path", "")))).exists()
    ]
    documents_dir = _documents_dir(store)
    orphan_dirs = (
        sorted(
            child.name
            for child in documents_dir.iterdir()
            if child.is_dir() and child.name not in indexed_ids
        )
        if documents_dir.exists()
        else []
    )

    lock_file = _lock_path(store)
    lock_exists = lock_file.exists()
    lock_stale = False
    if lock_exists:
        age = time.time() - lock_file.stat().st_mtime
        lock_stale = age > STALE_LOCK_AGE_SECONDS

    healthy = not missing_ir and not orphan_dirs and not lock_stale
    return {
        "status": "ok" if healthy else "warning",
        "store_dir": str(store),
        "document_count": len(entries),
        "active": sum(1 for entry in entries if entry.get("status") == "active"),
        "superseded": sum(1 for entry in entries if entry.get("status") == "superseded"),
        "missing_ir": missing_ir,
        "orphan_dirs": orphan_dirs,
        "lock": {"exists": lock_exists, "stale": lock_stale},
    }

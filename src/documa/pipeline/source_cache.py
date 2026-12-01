"""Opt-in, authorization-partitioned revalidation of remote PDF pipeline outputs."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit
from uuid import uuid4

from filelock import FileLock, Timeout

from documa.core.errors import DocumaError, DocumaErrorDetail
from documa.core.version import __version__
from documa.sources import (
    MaterializedSource,
    RemoteReuse,
    _drive_ref,
    materialize_source,
)
from documa.storage.payloads import write_payload


_VERSION = 1
_MODES = {"off", "metadata", "payload"}
_DEFAULT_TTL = 7 * 24 * 60 * 60
_DEFAULT_BYTES = 1024 * 1024 * 1024
_KEY = re.compile(r"[0-9a-f]{64}")
_BLOB = re.compile(r"[0-9a-f]{64}-[0-9a-f]{64}\.pdf")
_ARTIFACT_FIELDS = ("output_path", "pipeline_report_path", "search_index_path")
_FIXED_OUTPUTS = {
    "documa.ir.json",
    "pipeline_report.json",
    "documa.search.idx",
    "documa.json",
    "documa.md",
    "documa.rag.json",
    "documa.blocks.json",
}


def _error(code: str, message: str) -> DocumaError:
    return DocumaError(DocumaErrorDetail(code, message, recoverable=True))


def _key(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


@dataclass(frozen=True)
class _Cache:
    root: Path
    mode: str
    scope: str
    ttl: int
    quota: int

    @property
    def index(self) -> Path:
        return self.root / "records.json"

    @property
    def blobs(self) -> Path:
        return self.root / "blobs"

    def lock(self) -> FileLock:
        return FileLock(str(self.root / "cache.lock"), timeout=120)


def _config(*, allow_disabled: bool = False) -> _Cache | None:
    mode = os.environ.get("DOCUMA_SOURCE_CACHE_MODE", "off").strip().casefold()
    if mode not in _MODES:
        raise _error(
            "SOURCE_CACHE_CONFIG_INVALID",
            "Choose off, metadata, or payload for DOCUMA_SOURCE_CACHE_MODE.",
        )
    scope = os.environ.get("DOCUMA_SOURCE_CACHE_SCOPE", "").strip()
    if (mode == "off" and not allow_disabled) or not scope:
        return None
    try:
        ttl = int(os.environ.get("DOCUMA_SOURCE_CACHE_TTL_SECONDS", _DEFAULT_TTL))
        quota = int(os.environ.get("DOCUMA_SOURCE_CACHE_MAX_BYTES", _DEFAULT_BYTES))
        if min(ttl, quota) < 1:
            raise ValueError
    except ValueError:
        raise _error(
            "SOURCE_CACHE_CONFIG_INVALID",
            "The source cache TTL and size limit must be positive integers.",
        ) from None
    root = Path(
        os.environ.get("DOCUMA_SOURCE_CACHE_DIR", ".documa/source-cache")
    ).resolve()
    return _Cache(root, mode, _key(scope), ttl, quota)


def _is_remote(source: str) -> bool:
    try:
        return urlsplit(os.fspath(source)).scheme.casefold() in {
            "http",
            "https",
            "gdrive",
            "google-drive",
        }
    except (TypeError, ValueError):
        return False


def _read_index(cache: _Cache) -> dict[str, dict[str, Any]]:
    if not cache.index.is_file():
        return {}
    try:
        data = json.loads(cache.index.read_text(encoding="utf-8"))
        if data.get("version") == _VERSION and isinstance(data.get("records"), dict):
            return {
                key: value
                for key, value in data["records"].items()
                if _KEY.fullmatch(key) and isinstance(value, dict)
            }
    except (AttributeError, ValueError):
        pass
    return {}


def _blob_path(cache: _Cache, name: object) -> Path | None:
    if isinstance(name, str) and _BLOB.fullmatch(name):
        return cache.blobs / name
    return None


def _collect(
    cache: _Cache, records: dict[str, dict[str, Any]], *, evict: bool = True
) -> None:
    now = time.time()
    if evict:
        for ident, row in list(records.items()):
            updated = row.get("updated")
            if (
                not isinstance(updated, (float, int))
                or not math.isfinite(updated)
                or now - updated > cache.ttl
            ):
                del records[ident]

    def cost() -> int:
        payload = 0
        for name in {
            row.get("blob")
            for row in records.values()
            if isinstance(row.get("blob"), str)
        }:
            blob = _blob_path(cache, name)
            if blob is not None and blob.is_file():
                payload += blob.stat().st_size
        return payload + len(json.dumps(records, ensure_ascii=False).encode("utf-8"))

    while evict and records and cost() > cache.quota:
        oldest = min(records, key=lambda ident: records[ident]["updated"])
        del records[oldest]

    if cache.root.resolve() != cache.root or cache.blobs.is_symlink():
        raise _error(
            "SOURCE_CACHE_PATH_INVALID",
            "The source cache path changed or contains a symbolic blob directory.",
        )
    write_payload(cache.index, {"version": _VERSION, "records": records})
    retained = {
        row.get("blob") for row in records.values() if isinstance(row.get("blob"), str)
    }
    if cache.blobs.is_dir():
        for path in cache.blobs.iterdir():
            if (
                _BLOB.fullmatch(path.name)
                and path.name not in retained
                and (path.is_file() or path.is_symlink())
            ):
                path.unlink(missing_ok=True)


def _relative_path(root: Path, relative: str) -> Path | None:
    path = Path(relative)
    if path.anchor or ".." in path.parts:
        return None
    if path.as_posix() not in _FIXED_OUTPUTS and (
        len(path.parts) < 2 or path.parts[0] != "assets"
    ):
        return None
    return path if (root / path).resolve().is_relative_to(root) else None


def _checked_artifacts(
    artifact: object,
) -> tuple[Path, dict[str, str], dict[str, Any]] | None:
    if not isinstance(artifact, dict) or not isinstance(artifact.get("directory"), str):
        return None
    directory = Path(artifact["directory"]).resolve()
    manifest = artifact.get("manifest")
    result = artifact.get("result")
    if (
        not isinstance(manifest, dict)
        or "documa.ir.json" not in manifest
        or not isinstance(result, dict)
    ):
        return None
    try:
        output_paths = [result.get(name) for name in _ARTIFACT_FIELDS]
        output_paths.extend((result.get("export_paths") or {}).values())
        if any(
            Path(name).resolve().relative_to(directory).as_posix() not in manifest
            for name in output_paths
            if name
        ):
            return None
        for relative, expected in manifest.items():
            path = _relative_path(directory, relative)
            if (
                path is None
                or not isinstance(expected, str)
                or _file_digest(directory / path) != expected
            ):
                return None
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return directory, manifest, result


def _output_manifest(directory: Path, result: dict[str, Any]) -> dict[str, str]:
    listed = [result.get(key) for key in _ARTIFACT_FIELDS]
    listed.extend((result.get("export_paths") or {}).values())
    assets = directory / "assets"
    if assets.is_dir():
        listed.extend(str(path) for path in assets.rglob("*") if path.is_file())
    manifest = {}
    for name in listed:
        if name:
            path = Path(name).resolve()
            relative = path.relative_to(directory).as_posix()
            manifest[relative] = _file_digest(path)
    return manifest


def _copy_artifact(source: Path, destination: Path, digest: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
    try:
        shutil.copyfile(source, temporary)
        if _file_digest(temporary) != digest:
            raise _error(
                "SOURCE_CACHE_ARTIFACT_CHANGED",
                "A remote source output changed during publication.",
            )
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def _publish(
    directory: Path,
    manifest: dict[str, str],
    result: dict[str, Any],
    out: str | Path,
) -> dict[str, Any]:
    requested = Path(out)
    target = requested.resolve()
    for relative, digest in manifest.items():
        path = _relative_path(target, relative)
        if path is None:
            raise _error(
                "SOURCE_CACHE_PATH_INVALID",
                "A generated output path escapes the selected output directory.",
            )
        if directory != target:
            _copy_artifact(directory / path, target / path, digest)
    output = dict(result)
    for name in _ARTIFACT_FIELDS:
        if output.get(name):
            output[name] = str(
                requested / Path(output[name]).resolve().relative_to(directory)
            )
    if output.get("export_paths"):
        output["export_paths"] = {
            name: str(requested / Path(path).resolve().relative_to(directory))
            for name, path in output["export_paths"].items()
        }
    return output


def _dist_version(distribution: str) -> str | None:
    try:
        return version(distribution)
    except PackageNotFoundError:
        return None


def process_cached_source(
    source: str,
    source_url: str | None,
    out: str | None,
    settings: dict[str, Any],
    execute: Callable[[MaterializedSource, str | None], dict[str, Any]],
) -> dict[str, Any]:
    """Run the existing pipeline, reusing verified output only with enabled storage and scope."""
    cache = _config() if out and _is_remote(source) else None
    if cache is None:
        with materialize_source(source, source_url) as resolved:
            return execute(resolved, out)
    try:
        cache.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with cache.lock():
            return _process_locked(cache, source, source_url, out, settings, execute)
    except Timeout:
        raise _error(
            "SOURCE_CACHE_BUSY", "The local source cache is busy. Retry the operation."
        ) from None


def _process_locked(
    cache, source, source_url, out, settings, execute
) -> dict[str, Any]:
    origin = source_url or os.fspath(source)
    token = (
        os.environ.get("DOCUMA_GOOGLE_DRIVE_ACCESS_TOKEN", "").strip()
        if not source_url and _drive_ref(origin)
        else ""
    )
    identity = _key(
        {
            "scope": cache.scope,
            "source": os.fspath(source),
            "origin": origin,
            "authorization": token,
        }
    )
    fingerprint = _key(
        {
            "version": _VERSION,
            "documa": __version__,
            "settings": settings,
            "dependencies": {
                name: _dist_version(name)
                for name in ("PyMuPDF", "rust-pdf", "rust-office", "lingxi")
            },
        }
    )
    records = _read_index(cache)
    row = records.get(identity) or {}
    updated = row.get("updated")
    if (
        not isinstance(updated, (int, float))
        or not math.isfinite(updated)
        or time.time() - updated > cache.ttl
    ):
        row = {}
    operations = (
        row.get("operations") if isinstance(row.get("operations"), dict) else {}
    )
    saved = _checked_artifacts(operations.get(fingerprint))
    blob = _blob_path(cache, row.get("blob")) if cache.mode == "payload" else None
    if blob is not None and (
        blob.is_symlink()
        or not blob.is_file()
        or _file_digest(blob) != row.get("source_digest")
    ):
        blob = None
    previous = (
        row.get("validators")
        if (saved or blob) and isinstance(row.get("validators"), dict)
        else {}
    )
    transfer = RemoteReuse(previous, token)
    with materialize_source(source, source_url, reuse=transfer) as resolved:
        if transfer.not_modified and not transfer.cacheable:
            records.pop(identity, None)
            _collect(cache, records)
            transfer = RemoteReuse({}, token)
            with materialize_source(source, source_url, reuse=transfer) as fetched:
                return _complete(
                    cache,
                    identity,
                    fingerprint,
                    records,
                    {},
                    None,
                    None,
                    fetched,
                    out,
                    execute,
                )
        if transfer.not_modified:
            if saved is not None:
                saved = _checked_artifacts(operations.get(fingerprint))
            if saved is None and blob is None:
                with materialize_source(
                    source, source_url, reuse=RemoteReuse({}, token)
                ) as fetched:
                    return _complete(
                        cache,
                        identity,
                        fingerprint,
                        records,
                        row,
                        None,
                        None,
                        fetched,
                        out,
                        execute,
                    )
        return _complete(
            cache,
            identity,
            fingerprint,
            records,
            row,
            saved,
            blob,
            resolved,
            out,
            execute,
        )


def _complete(
    cache, identity, fingerprint, records, row, saved, blob, resolved, out, execute
) -> dict[str, Any]:
    transfer = resolved.reuse
    provenance = row.get("provenance") if transfer.not_modified else resolved.provenance
    digest = provenance.get("sha256") if isinstance(provenance, dict) else None
    if not transfer.cacheable:
        if identity in records:
            del records[identity]
            _collect(cache, records)
        saved, blob, row = None, None, {}
    same = bool(digest and digest == row.get("source_digest"))
    downloaded = (
        0 if transfer.not_modified else int((provenance or {}).get("byte_count", 0))
    )
    if saved and same:
        directory, manifest, result = saved
        output = _publish(directory, manifest, result, out)
        executed = False
    else:
        if transfer.not_modified:
            resolved = MaterializedSource(str(blob), provenance, transfer)
        with tempfile.TemporaryDirectory(
            prefix="staging-", dir=cache.root
        ) as temporary:
            directory = Path(temporary).resolve()
            result = execute(resolved, str(directory))
            if result.get("status") != "ok":
                return result
            manifest = _output_manifest(directory, result)
            output = _publish(directory, manifest, result, out)
        executed = True

    if transfer.cacheable and isinstance(digest, str) and _KEY.fullmatch(digest):
        destination = Path(out).resolve()
        operations = (
            row.get("operations", {}).copy()
            if same and isinstance(row.get("operations"), dict)
            else {}
        )
        operations[fingerprint] = {
            "directory": str(destination),
            "manifest": manifest,
            "result": _publish(destination, manifest, output, str(destination)),
        }
        entry = {
            "scope": cache.scope,
            "source_digest": digest,
            "provenance": provenance,
            "validators": transfer.observed,
            "operations": operations,
            "updated": time.time(),
        }
        if (
            cache.mode == "payload"
            and int((provenance or {}).get("byte_count", 0)) <= cache.quota
        ):
            if cache.blobs.is_symlink():
                raise _error(
                    "SOURCE_CACHE_PATH_INVALID",
                    "The cache blob directory must not be a symbolic link.",
                )
            name = f"{cache.scope}-{digest}.pdf"
            payload = cache.blobs / name
            if payload.is_symlink():
                raise _error(
                    "SOURCE_CACHE_PATH_INVALID",
                    "The cache blob path must not be a symbolic link.",
                )
            if (
                Path(resolved.path).is_file()
                and Path(resolved.path).resolve() != payload.resolve()
            ):
                _copy_artifact(Path(resolved.path), payload, digest)
            if payload.is_file() and _file_digest(payload) == digest:
                entry["blob"] = name
        records[identity] = entry
        _collect(cache, records)
    return {
        **output,
        "source_cache": {
            "mode": cache.mode,
            "revalidated": transfer.not_modified,
            "payload_bytes": downloaded,
            "parse_executed": executed,
        },
    }


def clear_source_cache() -> dict[str, Any]:
    """Remove only generated cache records and unreferenced blobs for the configured scope."""
    cache = _config(allow_disabled=True)
    if cache is None or not cache.root.exists():
        return {"status": "ok", "removed": 0}
    try:
        with cache.lock():
            records = _read_index(cache)
            remaining = {
                key: row
                for key, row in records.items()
                if row.get("scope") != cache.scope
            }
            _collect(cache, remaining, evict=False)
            return {"status": "ok", "removed": len(records) - len(remaining)}
    except Timeout:
        return {
            "status": "error",
            "code": "SOURCE_CACHE_BUSY",
            "message": "The local source cache is busy.",
        }

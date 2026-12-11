"""Versioned, source-verified TypeScript SCIP references for CodeGraph."""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from documa.codegraph.errors import CodeGraphError
from documa.codegraph.git_adapter import GitBlob, _relative, git_blob_bytes, git_commit, git_tree, require_git_root
from documa.codegraph.models import stable_id
from documa.codegraph.scip import ScipIndexAdapter
from documa.codegraph.scip_wire import load_scip_index
from documa.codegraph.scope import DEFAULT_EXCLUDED_DIRS

_TS_EXTENSIONS = {".ts", ".tsx", ".mts", ".cts"}
_LINES = re.compile(r"\r\n|[\r\n\u2028\u2029]")
_EXPORT = re.compile(r"^\s*export\s*(?:\{|\*)")
_IMPORT = re.compile(r"^\s*import\b")


@dataclass(frozen=True)
class PreciseIndex:
    revision: str
    producer: str
    index_hash: str
    manifest_hash: str
    files: int
    occurrences: list[tuple]


def _sha(data: bytes) -> str:
    return sha256(data).hexdigest()


def _in_scope(path: str, scope: dict[str, Any], prefixes: tuple[str, ...] = ()) -> bool:
    pure = PurePosixPath(path)
    if pure.suffix.casefold() not in _TS_EXTENSIONS or any(part in DEFAULT_EXCLUDED_DIRS for part in pure.parts):
        return False
    include, exclude = scope["include"], scope["exclude"]
    if include and not any(fnmatch(path, pattern) for pattern in include):
        return False
    if exclude and any(fnmatch(path, pattern) for pattern in exclude):
        return False
    return any(root == "." or pure.is_relative_to(root) for root in scope["source_roots"]) and (
        not prefixes or any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)
    )


def _unique_fields(items):
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("duplicate manifest field")
    return fields


def _manifest(path: Path, revision: str, index_hash: str) -> tuple[dict, str]:
    try:
        with path.open("rb") as stream:
            raw = stream.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("manifest size")
        manifest = json.loads(raw, object_pairs_hook=_unique_fields)
    except (OSError, ValueError) as exc:
        raise CodeGraphError("SCIP_MANIFEST_INVALID", "Provide a readable SCIP source manifest.") from exc
    if (
        not isinstance(manifest, dict) or manifest.get("commit") != revision
        or manifest.get("index_sha256") != index_hash or not isinstance(manifest.get("files"), dict)
    ):
        raise CodeGraphError("SCIP_MANIFEST_INVALID", "The source manifest must bind this index hash to the pinned commit.")
    return manifest["files"], _sha(raw)


def _position(line: str, offset: int, encoding: int) -> int:
    if offset < 0:
        raise ValueError("negative position")
    if encoding == 3 and offset <= len(line):
        return offset
    if encoding in {1, 2}:
        wire = "utf-8" if encoding == 1 else "utf-16-le"
        raw = line.encode(wire)
        position = offset if encoding == 1 else offset * 2
        if position <= len(raw):
            return len(raw[:position].decode(wire))
    raise ValueError("position outside source")


def _span(occurrence, lines, encoding):
    if occurrence.HasField("single_line_range"):
        item = occurrence.single_line_range
        values = [item.line, item.start_character, item.end_character]
    elif occurrence.HasField("multi_line_range"):
        item = occurrence.multi_line_range
        values = [item.start_line, item.start_character, item.end_line, item.end_character]
    else:
        values = list(occurrence.range)
    if len(values) not in (3, 4):
        raise ValueError("invalid position range")
    span = ScipIndexAdapter.occurrence_span({"range": values})
    first, last = span.start_line, span.end_line
    if not 1 <= first <= last <= len(lines):
        raise ValueError("line outside source")
    start = _position(lines[first - 1], span.start_column, encoding)
    end = _position(lines[last - 1], span.end_column, encoding)
    if first == last and end < start:
        raise ValueError("inverted position range")
    return first, last, start, end


def prepare_scip_index(
    root: Path, scope: dict[str, Any], workspace: str, scip_path: Path, commit: str, manifest_path: Path,
) -> PreciseIndex:
    require_git_root(root)
    revision = git_commit(root, commit)
    if revision != commit:
        raise CodeGraphError("SCIP_COMMIT_REQUIRED", "Pin SCIP imports to a full Git commit object ID.")
    index, raw = load_scip_index(scip_path)
    digest = _sha(raw)
    recorded, manifest_hash = _manifest(manifest_path, revision, digest)
    producer = index.metadata.tool_info
    if producer.name != "scip-typescript" or not producer.version or index.metadata.version != 0:
        raise CodeGraphError("SCIP_PRODUCER_UNSUPPORTED", "This import supports TypeScript indexes from scip-typescript.")
    try:
        uri = urlsplit(index.metadata.project_root)
        if uri.scheme != "file" or uri.netloc not in {"", "localhost"} or uri.query or uri.fragment:
            raise ValueError("nonlocal project URI")
        indexed_root = Path(url2pathname(uri.path))
        if not indexed_root.is_absolute():
            raise ValueError("relative project URI")
        prefix = indexed_root.resolve().relative_to(root)
    except (OSError, ValueError) as exc:
        raise CodeGraphError("SCIP_ROOT_MISMATCH", "The SCIP project root must be within this repository.") from exc
    if index.metadata.text_document_encoding not in (0, 1):
        raise CodeGraphError("SCIP_ENCODING_UNSUPPORTED", "SCIP source files must use UTF-8.")
    docs = {}
    for document in index.documents:
        if document.language and not document.language.casefold().startswith("typescript"):
            raise CodeGraphError("SCIP_PRODUCER_UNSUPPORTED", "Only TypeScript source documents are supported.")
        relative = _relative(document.relative_path.encode("utf-8"))
        path = (PurePosixPath(prefix.as_posix()) / relative).as_posix()
        if path in docs or not _in_scope(path, scope):
            raise CodeGraphError("SCIP_SCOPE_MISMATCH", "The index includes duplicate or out-of-scope source paths.")
        docs[path] = document
    if docs.keys() != recorded.keys():
        raise CodeGraphError("SCIP_MANIFEST_INVALID", "The source manifest must list every indexed path exactly once.")
    blobs = git_tree(root, revision, docs.__contains__)
    if blobs.keys() != docs.keys():
        raise CodeGraphError("SCIP_SOURCE_MISMATCH", "An indexed path is missing from the pinned commit.")
    bodies = git_blob_bytes(root, list(blobs.values()))
    entries = []
    for path, document in docs.items():
        blob = blobs[path]
        body = bodies[path]
        proof = recorded[path]
        body_hash = _sha(body)
        if not isinstance(proof, dict) or proof.get("blob") != blob.oid or proof.get("sha256") != body_hash:
            raise CodeGraphError("SCIP_SOURCE_MISMATCH", f"The source digest differs at {path}.")
        try:
            text = body.decode("utf-8")
            if document.text and document.text != text:
                raise ValueError("embedded source differs")
            lines = _LINES.split(text)
            # Legacy scip-typescript emits its TypeScript UTF-16 offsets without the enum.
            encoding = document.position_encoding or 2
            for occurrence in document.occurrences:
                if not occurrence.symbol:
                    continue
                first, last, start, end = _span(occurrence, lines, encoding)
                if first == last and start == end:
                    continue
                spelling = lines[first - 1][start:end] if first == last else ""
                symbol = occurrence.symbol
                identity = f"{path}\0{symbol}" if symbol.startswith("local ") else symbol
                if occurrence.symbol_roles & 1:
                    role = "definition"
                elif _EXPORT.match(lines[first - 1]):
                    role = "re_export"
                elif occurrence.symbol_roles & 2 or _IMPORT.match(lines[first - 1]):
                    role = "import"
                else:
                    role = "reference"
                ref = "scip:" + stable_id("sr", workspace, digest, path, identity, str(first), str(last), str(start), str(end), role)
                name = spelling if spelling.isidentifier() else ""
                entries.append((ref, revision, identity, symbol, name, role, path,
                                first, last, start, end, blob.oid, blob.size, body_hash))
                if len(entries) > 250_000:
                    raise CodeGraphError("SCIP_INDEX_SIZE_INVALID", "The index exceeds the supported occurrence count.")
        except (UnicodeError, ValueError) as exc:
            raise CodeGraphError("SCIP_SOURCE_POSITION_INVALID", f"Invalid indexed source or span at {path}.") from exc
    return PreciseIndex(revision, f"{producer.name}/{producer.version}", digest, manifest_hash, len(docs), entries)


def _has_index(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scip_indexes'").fetchone() is not None


def publish_scip_index(conn: sqlite3.Connection, index: PreciseIndex) -> dict[str, Any]:
    conn.execute("""CREATE TABLE IF NOT EXISTS scip_indexes (
        revision TEXT PRIMARY KEY, producer TEXT NOT NULL, index_hash TEXT NOT NULL,
        manifest_hash TEXT NOT NULL, files INTEGER NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scip_occurrences (
        ref_id TEXT PRIMARY KEY, revision TEXT NOT NULL REFERENCES scip_indexes(revision) ON DELETE CASCADE,
        identity TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL,
        path TEXT NOT NULL, first INTEGER NOT NULL, last INTEGER NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
        blob TEXT NOT NULL, size INTEGER NOT NULL, hash TEXT NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS scip_name ON scip_occurrences(revision,name)")
    conn.execute("CREATE INDEX IF NOT EXISTS scip_symbol ON scip_occurrences(revision,symbol)")
    conn.execute("CREATE INDEX IF NOT EXISTS scip_identity ON scip_occurrences(revision,identity)")
    previous = conn.execute("SELECT index_hash,manifest_hash FROM scip_indexes WHERE revision=?", (index.revision,)).fetchone()
    reused = bool(previous and previous["index_hash"] == index.index_hash and previous["manifest_hash"] == index.manifest_hash)
    if not reused:
        conn.execute("DELETE FROM scip_occurrences WHERE revision=?", (index.revision,))
        conn.execute("DELETE FROM scip_indexes WHERE revision=?", (index.revision,))
        conn.execute("INSERT INTO scip_indexes VALUES(?,?,?,?,?)",
                     (index.revision, index.producer, index.index_hash, index.manifest_hash, index.files))
        conn.executemany("INSERT OR IGNORE INTO scip_occurrences VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", index.occurrences)
    return {"commit": index.revision, "producer": index.producer, "index_sha256": index.index_hash,
            "files": index.files, "occurrences": len(index.occurrences), "reused": reused}


def clear_scip_indexes(conn: sqlite3.Connection) -> None:
    if _has_index(conn):
        conn.execute("DELETE FROM scip_occurrences")
        conn.execute("DELETE FROM scip_indexes")


def _evidence(row, body: bytes):
    if _sha(body) != row["hash"]:
        raise CodeGraphError("SCIP_SOURCE_MISMATCH", "The precise evidence source no longer matches the pinned blob.")
    lines = _LINES.split(body.decode("utf-8"))
    first, last, start, end = row["first"], row["last"], row["start"], row["end"]
    text = "\n".join(lines[first - 1:min(last, first + 23)])
    return {
        "blockId": row["ref_id"], "sourceLocator": row["path"], "body": text,
        "sourceSpan": {"startLine": first, "endLine": last, "startColumn": start, "endColumn": end},
        "sourceHash": "sha256:" + row["hash"], "revision": row["revision"], "sourceFreshness": "immutable",
        "evidenceKind": row["role"], "columnEncoding": "unicode-codepoint", "scipSymbol": row["symbol"],
        "blob": row["blob"], "contentHash": "sha256:" + _sha(text.encode("utf-8")), "completeBlock": last < first + 24,
    }


def read_scip_evidence(conn, root: Path, scope: dict[str, Any], ref: str):
    row = conn.execute("SELECT * FROM scip_occurrences WHERE ref_id=?", (ref,)).fetchone() if _has_index(conn) else None
    if row is None or not _in_scope(row["path"], scope):
        raise CodeGraphError("CODE_GRAPH_BLOCK_NOT_FOUND", "The precise evidence reference is outside the active scope.")
    blob = git_tree(root, row["revision"], lambda path: path == row["path"]).get(row["path"])
    if blob is None or blob.oid != row["blob"] or blob.size != row["size"]:
        raise CodeGraphError("SCIP_SOURCE_MISMATCH", "The precise evidence revision does not contain the recorded blob.")
    return _evidence(row, git_blob_bytes(root, [blob])[row["path"]])


def query_scip_index(
    conn, root: Path, scope: dict[str, Any], selectors: list[str], head_ref: str, prefixes: tuple[str, ...],
) -> tuple[dict[str, Any] | None, str | None]:
    if not selectors or not _has_index(conn):
        return None, None
    revision = git_commit(root, "HEAD" if head_ref == "worktree" else head_ref)
    index = conn.execute("SELECT * FROM scip_indexes WHERE revision=?", (revision,)).fetchone()
    if index is None:
        return None, "revision_not_indexed"
    identities = {}
    for selector in selectors[:12]:
        for item in conn.execute(
            """SELECT identity,path FROM scip_occurrences
                WHERE revision=? AND (name=? OR symbol=?)
                ORDER BY CASE WHEN symbol=? THEN 0 ELSE 1 END,identity,path LIMIT 48""",
            (revision, selector, selector, selector),
        ):
            if _in_scope(item["path"], scope, prefixes):
                identities.setdefault(item["identity"], selector)
    entries, evidence = [], []
    stale = set()
    bodies = {}
    for identity, selector in list(identities.items())[:12]:
        rows = [
            row for row in conn.execute(
                """SELECT * FROM scip_occurrences WHERE revision=? AND identity=?
                    ORDER BY CASE role WHEN 'definition' THEN 0 WHEN 're_export' THEN 1
                               WHEN 'reference' THEN 2 ELSE 3 END,path,first,start LIMIT 60""",
                (revision, identity),
            ) if _in_scope(row["path"], scope, prefixes)
        ]
        definitions = [row for row in rows if row["role"] == "definition"]
        if not definitions:
            continue
        if head_ref == "worktree":
            fresh = []
            for row in rows:
                path = row["path"]
                if path not in bodies:
                    source = root / path
                    try:
                        if source.resolve() != source or source.stat().st_size != row["size"]:
                            raise OSError("source changed")
                        bodies[path] = source.read_bytes()
                    except OSError:
                        bodies[path] = b""
                if _sha(bodies[path]) == row["hash"]:
                    fresh.append(row)
                else:
                    stale.add(path)
            rows = fresh
            definitions = [row for row in rows if row["role"] == "definition"]
        if not definitions:
            continue
        first = definitions[0]
        entries.append({"id": first["ref_id"], "kind": "scip_symbol", "symbol": first["symbol"],
                        "name": selector, "path": first["path"], "line": first["first"], "revision": revision})
        evidence.extend(rows[:8])
    if not entries:
        return None, "stale_worktree" if stale else "symbol_not_indexed"
    selected = list({record["ref_id"]: record for record in evidence}.values())[:18]
    if head_ref != "worktree":
        blobs = {row["path"]: GitBlob(row["path"], row["blob"], row["size"]) for row in selected}
        bodies = git_blob_bytes(root, list(blobs.values()))
    return {
        "entries": entries, "evidence": [_evidence(row, bodies[row["path"]]) for row in selected],
        "revision": revision, "index_sha256": index["index_hash"],
        "coverage": {"precise_index": index["producer"], "stale_files": len(stale),
                     "ambiguous": len(entries) > len(set(selectors)), "position_encoding": "unicode-codepoint"},
    }, None

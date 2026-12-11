"""Freeze directory-store reference data and test SQLite snapshot publication."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter


def publication_probe(directory: Path) -> dict:
    with TemporaryDirectory(dir=directory) as temp:
        root = Path(temp)
        source, stage, target = (root / name for name in ("source.db", "stage.db", "published.db"))
        with closing(sqlite3.connect(source)) as connection:
            assert connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0] == "delete"
            connection.execute("CREATE TABLE payload(value TEXT)")
            connection.execute("INSERT INTO payload VALUES('committed')")
            connection.commit()
            connection.execute("INSERT INTO payload VALUES('cancelled')")
            connection.rollback()
            with closing(sqlite3.connect(stage)) as backup:
                connection.backup(backup)
                assert backup.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        publish = os.rename if os.name == "nt" else os.link
        target.write_bytes(b"existing")
        try:
            publish(stage, target)
        except FileExistsError:
            assert target.read_bytes() == b"existing"
        else:
            raise AssertionError("publication overwrote an existing destination")
        target.unlink()
        publish(stage, target)
        assert all(p.suffix == ".db" for p in root.iterdir())
        with closing(sqlite3.connect(target.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
            assert reader.execute("SELECT value FROM payload").fetchall() == [("committed",)]
    return {"platform": platform.platform(), "sqlite": sqlite3.sqlite_version, "publish": publish.__name__}


def _fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def baseline(source: Path, workspace: Path) -> dict:
    from documa.collections.sqlite_index import build_collection_index

    registry_path = source / "registry.json"
    registry = registry_path.read_bytes()
    entries = json.loads(registry)["documents"]
    report = {}
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "registry.json").write_bytes(registry)
    for entry in entries:
        relative = Path(entry["ir_path"])
        original = (source / relative).resolve()
        if not original.is_relative_to(source.resolve()) or relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Invalid source IR path for {entry['document_id']}")
        target = workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, target)
        fingerprint = _fingerprint(target)
        assert fingerprint == _fingerprint(original), "IR changed while preparing benchmark"
        report[entry["document_id"]] = {"sha256": fingerprint, "bytes": target.stat().st_size}
    assert registry == registry_path.read_bytes()
    started = perf_counter()
    result = build_collection_index(workspace)
    assert result["status"] == "ok", result
    elapsed = (perf_counter() - started) * 1000
    return {
        "source": str(source), "reference": result,
        "ir_files": len(report), "ir_bytes": sum(row["bytes"] for row in report.values()),
        "manifest": report, "rebuild_ms": elapsed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result = {"publication": publication_probe(args.output.parent)}
    if args.source is not None:
        if args.workspace is None:
            parser.error("--source requires --workspace")
        result["baseline"] = baseline(args.source, args.workspace)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({key: value if key == "publication" else value["reference"] for key, value in result.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

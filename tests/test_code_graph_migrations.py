"""Verify genuine v1 migration, recovery, and publication boundaries."""

from __future__ import annotations

from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3

import pytest

from documa.codegraph import (
    CODE_GRAPH_SCHEMA_VERSION,
    CodeGraphError,
    clear_code_graph,
    index_path,
    query_code_graph,
    restore_code_graph_backup,
    sync_code_graph,
    workspace_id_for_root,
)
from documa.codegraph.query_store import open_code_graph
from documa.codegraph.schema import migrations
from documa.codegraph import sync_state


def _files(root):
    root.mkdir()
    (root / "alpha.py").write_bytes(
        b"from beta import baseline\n\ndef caller():\n    return baseline()\n"
    )
    (root / "beta.py").write_bytes(b"def baseline():\n    return 'schema-v1'\n")


@pytest.fixture
def genuine_v1(tmp_path):
    root, store = tmp_path / "repo", tmp_path / "store"
    _files(root)
    workspace = workspace_id_for_root(root)
    path = index_path(workspace, store)
    path.parent.mkdir(parents=True)
    fixture = Path(__file__).parent / "fixtures" / "codegraph" / "schema-v1.sql"
    sql = fixture.read_text(encoding="utf-8").replace(
        "__WORKSPACE_ROOT__", root.as_posix().replace("'", "''")
    )
    sql = sql.replace("__WORKSPACE_ID__", workspace)
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(sql)
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    return root, store, workspace, path


def _version(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_migration_preserves_old_reader_and_verified_restore(genuine_v1):
    root, store, workspace, path = genuine_v1
    initial = query_code_graph(workspace, symbols=["beta.baseline"], store_dir=store)
    with closing(open_code_graph(workspace, store)) as previous_reader:
        generation = previous_reader.execute(
            "SELECT value FROM metadata WHERE key='active_generation'"
        ).fetchone()[0]
        assert previous_reader.execute("PRAGMA user_version").fetchone()[0] == 1
        result = sync_code_graph(root, store_dir=store)
        assert result["generation"] == generation
        assert not result["changed"]
        assert previous_reader.execute("PRAGMA user_version").fetchone()[0] == 1
        assert _version(path) == CODE_GRAPH_SCHEMA_VERSION
    current = query_code_graph(workspace, symbols=["beta.baseline"], store_dir=store)
    assert [node["nodeId"] for node in current["nodes"]] == [
        node["nodeId"] for node in initial["nodes"]
    ]
    with closing(open_code_graph(workspace, store)) as reader:
        schemas = {
            row[0]
            for row in reader.execute("SELECT schema_version FROM receipt_snapshots")
        }
        assert schemas == {"1", str(CODE_GRAPH_SCHEMA_VERSION)}
        assert reader.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    (backup,) = path.parent.glob("graph.v1-*.sqlite")
    assert backup.stem.split("-", 1)[1] == _digest(backup)
    raw = backup.read_bytes()
    backup.write_bytes(raw + b"modified")
    with pytest.raises(CodeGraphError) as mismatch:
        restore_code_graph_backup(workspace, backup, store)
    assert mismatch.value.code == "CODE_GRAPH_BACKUP_INVALID"
    assert _version(path) == CODE_GRAPH_SCHEMA_VERSION
    backup.write_bytes(raw)
    assert sync_code_graph(root, store_dir=store)["changed"] is False
    assert list(path.parent.glob("graph.v1-*.sqlite")) == [backup]
    assert restore_code_graph_backup(workspace, backup, store)["schema_version"] == 1
    assert _version(path) == 1
    restored = query_code_graph(workspace, symbols=["beta.baseline"], store_dir=store)
    assert restored["generation"] == generation
    assert list(path.parent.glob("graph.v2-*.sqlite"))


def test_interrupted_migration_preserves_existing_index_and_can_retry(
    genuine_v1, monkeypatch
):
    root, store, workspace, path = genuine_v1
    previous_sha = _digest(path)
    migrate = migrations._migrate_v1

    def interrupted(connection):
        migrate(connection)
        raise RuntimeError("interrupt migration before commit")

    monkeypatch.setattr(migrations, "_migrate_v1", interrupted)
    with pytest.raises(RuntimeError, match="interrupt migration"):
        sync_code_graph(root, store_dir=store)
    assert _version(path) == 1 and _digest(path) == previous_sha
    assert query_code_graph(workspace, symbols=["beta.baseline"], store_dir=store)[
        "nodes"
    ]
    monkeypatch.setattr(migrations, "_migrate_v1", migrate)
    assert sync_code_graph(root, store_dir=store)["status"] == "ok"
    assert _version(path) == CODE_GRAPH_SCHEMA_VERSION


def test_all_future_version_paths_refuse_without_modification(genuine_v1):
    root, store, workspace, path = genuine_v1
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA user_version=999")
        connection.commit()
    expected = _digest(path)
    for operation in (
        lambda: open_code_graph(workspace, store),
        lambda: clear_code_graph(workspace, store),
        lambda: sync_code_graph(root, store_dir=store),
    ):
        with pytest.raises(CodeGraphError) as error:
            operation()
        assert error.value.code == "CODE_GRAPH_VERSION_OUTDATED"
        assert _version(path) == 999 and _digest(path) == expected
    assert not list(path.parent.glob("graph.v*.sqlite"))


def test_failed_sync_keeps_prior_generation_and_clean_build_matches(
    tmp_path, monkeypatch
):
    root = tmp_path / "repo"
    _files(root)
    active, clean = tmp_path / "active", tmp_path / "clean"
    first = sync_code_graph(root, store_dir=active)
    workspace = first["workspace_id"]
    (root / "beta.py").write_bytes(b"def baseline():\n    return 'new-value'\n")
    resolver = sync_state._resolve_graph

    def interrupt(*args, **kwargs):
        resolver(*args, **kwargs)
        raise RuntimeError("interrupt sync")

    monkeypatch.setattr(sync_state, "_resolve_graph", interrupt)
    with pytest.raises(RuntimeError, match="interrupt sync"):
        sync_code_graph(root, store_dir=active)
    assert (
        query_code_graph(workspace, symbols=["beta.baseline"], store_dir=active)[
            "generation"
        ]
        == first["generation"]
    )
    monkeypatch.setattr(sync_state, "_resolve_graph", resolver)
    incremental = sync_code_graph(root, store_dir=active)
    rebuilt = sync_code_graph(root, store_dir=clean)
    assert incremental["generation"] == rebuilt["generation"]
    columns = ("node_id, content_hash", "edge_id, evidence_hash")
    for table, fields in zip(("nodes", "edges"), columns):
        with (
            closing(open_code_graph(workspace, active)) as left,
            closing(open_code_graph(workspace, clean)) as right,
        ):
            query = f"SELECT {fields} FROM {table} ORDER BY 1"
            assert list(left.execute(query)) == list(right.execute(query))



def test_first_sync_creates_workspace_before_acquiring_legacy_filelock(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    _files(root)
    original_lock = sync_state.FileLock

    def legacy_filelock(filename, **kwargs):
        assert Path(filename).parent.is_dir()
        return original_lock(filename, **kwargs)

    monkeypatch.setattr(sync_state, "FileLock", legacy_filelock)
    status = sync_code_graph(root, store_dir=tmp_path / "new-store")
    assert status["status"] == "ok"

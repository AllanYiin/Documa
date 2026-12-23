"""Performance paths must preserve graph semantics and source checks."""
from __future__ import annotations

import ast
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from documa.codegraph import (
    CodeGraphError, CodeGraphSnapshot, PythonCodeAdapter, query_code_graph, sync_code_graph,
)
from documa.codegraph.search import rank_entries
from documa.codegraph.store import open_code_graph


class Counter:
    name = "test"

    def count(self, text):
        return len(text.split())


def test_snapshot_pins_navigation_but_rechecks_evidence(tmp_path):
    source = tmp_path / "pay.py"
    source.write_text("def invoiceTotal(): return 11\n", encoding="utf-8")
    store = tmp_path / ".documa"
    sync = sync_code_graph(tmp_path, store_dir=store)
    workspace = sync["workspace_id"]
    graph = CodeGraphSnapshot(workspace, store)
    options = dict(workspace_id=workspace, intent="explore", store_dir=store)
    live = query_code_graph(**options, query="invoice total")
    with graph:
        first = graph.query("invoice total")
        assert first["nodes"]
        assert first == {**live, "graphFreshness": "snapshot", "freshness": {"state": "snapshot"}}
        first["coverage"]["python"].clear()
        assert graph.query("invoice total")["coverage"] == live["coverage"]
        assert graph.context("invoice total", token_counter=Counter())["evidence"]["blocks"]
        source.write_text("def receiptTotal(): return 22\n", encoding="utf-8")
        assert query_code_graph(**options, query="invoice total")["code"] == "CODE_GRAPH_STALE"
        with pytest.raises(CodeGraphError) as exc:
            with CodeGraphSnapshot(workspace, store):
                pytest.fail("stale source accepted")
        assert exc.value.code == "CODE_GRAPH_STALE"
        with pytest.raises(CodeGraphError) as exc:
            graph.context("invoice total", token_counter=Counter())
        assert exc.value.code == "CODE_GRAPH_SOURCE_STALE"
        updated = sync_code_graph(tmp_path, store_dir=store)
        assert updated["generation"] != sync["generation"]
        assert graph.query("invoice")["generation"] == sync["generation"]
        assert graph.query("invoice")["nodes"]
        assert not query_code_graph(**options, query="invoice")["nodes"]
        assert query_code_graph(**options, query="receipt")["nodes"]
        with pytest.raises(CodeGraphError) as exc:
            graph.context("invoice", token_counter=Counter())
        assert exc.value.code == "CODE_GRAPH_STALE"
    with pytest.raises(RuntimeError):
        graph.query("invoice")
    with graph:
        assert graph.query("receipt")["generation"] == updated["generation"]


def test_lexical_index_retains_preferred_and_scoped_candidates(tmp_path):
    for name, body in (("one", "def ReadHTTPServer(): pass"), ("two", "def parse(): pass")):
        (tmp_path / (name + ".py")).write_text(body, encoding="utf-8")
    store = tmp_path / ".documa"
    sync = sync_code_graph(tmp_path, store_dir=store)
    with closing(open_code_graph(sync["workspace_id"], store)) as conn:
        def paths(query, **options):
            ids = rank_entries(conn, query, limit=3, **options)
            return [conn.execute("SELECT source_locator FROM nodes WHERE node_id=?", (i,)).fetchone()[0] for i in ids]

        assert paths("HTTP server") == ["one.py"]
        assert not paths("HTTP server", scoped_paths={"two.py"})
        assert paths("HTTP", preferred_paths={"two.py"})[:2] == ["two.py", "one.py"]
        assert set(paths("", preferred_paths={"two.py"})) == {"two.py"}
        assert paths("", scoped_paths={"one.py"}, preferred_paths={"two.py"}) == []


def test_import_order_and_scoped_calls_in_nested_statements(tmp_path: Path):
    text = """from pkg import Service
try:
    import optional
except ImportError:
    import fallback
else:
    import alt
finally:
    import cleanup

def run(items):
    for item in items:
        if item:
            import inside
    match items:
        case []:
            import empty
    items[select()] += source().value
"""
    source = tmp_path / "worker.py"
    source.write_text(text, encoding="utf-8")
    parsed = PythonCodeAdapter().parse(str(tmp_path), str(tmp_path), str(source), "workspace")
    imports = [o for o in parsed.occurrences if o.role == "import"]
    assert [o.span.start_line for o in imports] == [
        node.lineno for node in ast.walk(ast.parse(text)) if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    assert [o.metadata["classification"] for o in imports] == [
        "runtime", "optional", "optional", "optional", "optional", "conditional", "local",
    ]
    assert [o.text for o in parsed.occurrences if o.role == "call"] == ["select", "source"]


def test_bounded_expansion_uses_adjacency_and_skips_lookup(tmp_path, monkeypatch):
    import documa.codegraph.service as service

    (tmp_path / "mod.py").write_text(
        "def start(): return mid()\ndef mid(): return end()\ndef end(): return start()\n", encoding="utf-8"
    )
    store = tmp_path / ".documa"
    sync = sync_code_graph(tmp_path, store_dir=store)
    statements = []

    def traced(*args):
        connection = open_code_graph(*args)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(service, "open_code_graph", traced)
    options = dict(workspace_id=sync["workspace_id"], store_dir=store, symbols=["mod.start"])
    assert len(query_code_graph(**options)["nodes"]) == 1
    assert not any("FROM edges" in sql for sql in statements)
    result = query_code_graph(**options, intent="callees", max_hops=5)
    assert [n["displayName"] for n in result["nodes"]] == ["start", "mid", "end"]
    assert [len(p["edgeIds"]) for p in result["proofPaths"]] == [1, 2]
    queries = [sql for sql in statements if "FROM edges" in sql]
    assert len(queries) == 3 and all("WHERE source_node_id=" in sql for sql in queries)
    assert len(query_code_graph(**options, intent="callers", max_nodes=2)["nodes"]) == 2
    with closing(sqlite3.connect(sync["index_path"])) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

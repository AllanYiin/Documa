"""Remote revalidation against local HTTP and Drive fixtures."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import json
import socket
from threading import Event, Thread
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from documa import sources
from documa.interfaces.tools import parse_document_tool, process_document_tool
from documa.pipeline import document_processing
from documa.pipeline.source_cache import clear_source_cache


@pytest.fixture
def pdf_bytes():
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), "Remote PDF fixture")
        return doc.tobytes()


@pytest.fixture
def cache_settings(tmp_path, monkeypatch):
    cache = tmp_path / "private-cache"
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_DIR", str(cache))
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_MODE", "metadata")
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_SCOPE", "account-one-for-fixtures")
    return cache


@pytest.fixture
def parse_calls(monkeypatch):
    parser = document_processing.adapter_for_source
    calls = []

    def count(*args, **kwargs):
        calls.append(args)
        return parser(*args, **kwargs)

    monkeypatch.setattr(document_processing, "adapter_for_source", count)
    return calls


@pytest.fixture
def origin(pdf_bytes, monkeypatch):
    state = {
        "files": {"/a": pdf_bytes, "/b": pdf_bytes},
        "etag": {"/a": '"r1"', "/b": '"r1"'},
        "headers": {},
        "errors": {},
        "requests": [],
        "entered": None,
        "resume": None,
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            route = urlsplit(self.path).path
            etag = state["etag"].get(route)
            extra = state["headers"].get(route, {})
            match = (
                etag is not None and self.headers.get("If-None-Match") == etag
            ) or (
                "Last-Modified" in extra
                and self.headers.get("If-Modified-Since") == extra["Last-Modified"]
            )
            status = state["errors"].get(route, 304 if match else 200)
            body = state["files"].get(route, b"") if status == 200 else b""
            state["requests"].append(
                (
                    route,
                    status,
                    self.headers.get("If-None-Match"),
                    self.headers.get("If-Modified-Since"),
                    len(body),
                )
            )
            if state["entered"]:
                state["entered"].set()
                state["resume"].wait(10)
            self.send_response(status)
            self.send_header("Content-Type", "application/pdf")
            if etag:
                self.send_header("ETag", etag)
            for key, value in extra.items():
                self.send_header(key, value)
            self.send_header(
                "Content-Length", str(len(body) + (20 if state.get("short") else 0))
            )
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original = sources._public_addresses

    def local_addresses(host, port):
        if host == "fixture-cache.test":
            return socket.getaddrinfo("127.0.0.1", port, type=socket.SOCK_STREAM)
        return original(host, port)

    monkeypatch.setattr(sources, "_public_addresses", local_addresses)
    try:
        yield f"http://fixture-cache.test:{server.server_port}", state
    finally:
        if state["resume"]:
            state["resume"].set()
        server.shutdown()
        server.server_close()
        thread.join()


def fetch(address, directory):
    return parse_document_tool(address, out=str(directory), pdf_provider="pymupdf")


def test_metadata_revalidates_without_body_or_parser_and_reuses_different_output(
    cache_settings,
    origin,
    parse_calls,
    tmp_path,
):
    address, state = origin
    first = fetch(address + "/a?signature=private-fixture-value", tmp_path / "first")
    second = fetch(address + "/a?signature=private-fixture-value", tmp_path / "second")
    assert first["status"] == second["status"] == "ok", (first, second)
    assert first["source_cache"]["payload_bytes"] > 0
    assert second["source_cache"] == {
        "mode": "metadata",
        "revalidated": True,
        "payload_bytes": 0,
        "parse_executed": False,
    }
    assert state["requests"][1][1:3] == (304, '"r1"')
    assert len(parse_calls) == 1
    assert (tmp_path / "first/documa.ir.json").read_bytes() == (
        tmp_path / "second/documa.ir.json"
    ).read_bytes()
    assert not list(cache_settings.rglob("*.pdf"))
    assert "private-fixture-value" not in (cache_settings / "records.json").read_text(
        encoding="utf-8"
    )


def test_changed_revision_reuses_only_equal_bytes_and_keeps_other_url(
    cache_settings, origin, parse_calls, tmp_path
):
    address, state = origin
    for path in ("a", "b"):
        assert fetch(address + "/" + path, tmp_path / path)["status"] == "ok"
    state["etag"]["/a"] = '"r2"'
    again = fetch(address + "/a", tmp_path / "a")
    assert again["source_cache"]["payload_bytes"] > 0
    assert not again["source_cache"]["parse_executed"]
    state["etag"]["/a"] = '"r3"'
    state["files"]["/a"] += b"\n% fixture revision\n"
    changed = fetch(address + "/a", tmp_path / "a")
    untouched = fetch(address + "/b", tmp_path / "b")
    assert (
        changed["source_cache"]["parse_executed"]
        and not changed["source_cache"]["revalidated"]
    )
    assert untouched["source_cache"]["payload_bytes"] == 0
    assert len(parse_calls) == 3


@pytest.mark.parametrize(
    "header",
    [{"Cache-Control": "private, no-store"}, {"Vary": "*"}, {"Vary": "X-Unbound"}],
)
def test_no_store_and_unknown_vary_never_publish_cache(
    cache_settings, origin, parse_calls, tmp_path, header
):
    address, state = origin
    state["headers"]["/a"] = header
    for _ in range(2):
        assert fetch(address + "/a", tmp_path / "out")["status"] == "ok"
    assert len(parse_calls) == 2
    assert [entry[1] for entry in state["requests"]] == [200, 200]
    assert not (cache_settings / "records.json").exists()


def test_last_modified_is_used_after_etag_absence(
    cache_settings, origin, parse_calls, tmp_path
):
    address, state = origin
    del state["etag"]["/a"]
    state["headers"]["/a"] = {
        "Last-Modified": "Wed, 21 Oct 2015 07:28:00 GMT",
        "Vary": "Accept-Encoding",
    }
    assert fetch(address + "/a", tmp_path / "out")["status"] == "ok"
    assert fetch(address + "/a", tmp_path / "out")["source_cache"]["payload_bytes"] == 0
    assert state["requests"][-1][2:4] == (None, "Wed, 21 Oct 2015 07:28:00 GMT")
    assert len(parse_calls) == 1


def test_missing_or_failed_representation_does_not_report_a_cache_hit(
    cache_settings, origin, parse_calls, tmp_path
):
    address, state = origin
    target = tmp_path / "out"
    first = fetch(address + "/a", target)
    assert first["status"] == "ok"
    ir = target / "documa.ir.json"
    expected = ir.read_bytes()
    state["errors"]["/a"] = 403
    blocked = fetch(address + "/a", target)
    assert blocked["error"]["code"] == "REMOTE_AUTH_REQUIRED"
    assert ir.read_bytes() == expected
    state["errors"].clear()
    state["etag"]["/a"] = '"different"'
    state["short"] = True
    incomplete = fetch(address + "/a", target)
    assert incomplete["error"]["code"] == "REMOTE_DOWNLOAD_INCOMPLETE"
    assert ir.read_bytes() == expected
    state["short"] = False
    ir.unlink()
    reloaded = fetch(address + "/a", target)
    assert reloaded["source_cache"]["parse_executed"]
    assert state["requests"][-1][2] is None
    assert len(parse_calls) == 2


def test_payload_scope_switch_raw_storage_and_clear_while_off(
    cache_settings, origin, parse_calls, tmp_path, monkeypatch
):
    address, state = origin
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_MODE", "payload")
    first = fetch(address + "/a", tmp_path / "out-a")
    assert first["source_cache"]["parse_executed"]
    blob = next(cache_settings.rglob("*.pdf"))
    assert blob.read_bytes() == state["files"]["/a"]
    # A missing derived artifact is recoverable from a revalidated, hash-checked blob.
    (tmp_path / "out-a/documa.ir.json").unlink()
    repaired = fetch(address + "/a", tmp_path / "out-a")
    assert (
        repaired["source_cache"]["parse_executed"]
        and repaired["source_cache"]["payload_bytes"] == 0
    )
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_SCOPE", "account-two-for-fixtures")
    isolated = fetch(address + "/a", tmp_path / "out-b")
    assert (
        isolated["source_cache"]["parse_executed"]
        and isolated["source_cache"]["payload_bytes"] > 0
    )
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_MODE", "off")
    assert clear_source_cache()["removed"] == 1
    assert blob.exists()
    uncached = fetch(address + "/a", tmp_path / "out-b")
    assert "source_cache" not in uncached
    assert len(parse_calls) == 4


def test_parallel_clear_waits_for_publish_without_touching_output(
    cache_settings, origin, tmp_path
):
    address, state = origin
    state["entered"], state["resume"] = Event(), Event()
    with ThreadPoolExecutor(max_workers=2) as worker:
        writing = worker.submit(fetch, address + "/a", tmp_path / "out")
        assert state["entered"].wait(10)
        clear = worker.submit(clear_source_cache)
        assert not clear.done()
        state["resume"].set()
        assert writing.result(timeout=15)["status"] == "ok"
        assert clear.result(timeout=15)["removed"] == 1
    assert (tmp_path / "out/documa.ir.json").is_file()
    assert (
        json.loads((cache_settings / "records.json").read_text(encoding="utf-8"))[
            "records"
        ]
        == {}
    )


def test_authorized_drive_revision_skips_media_and_parse(
    cache_settings, pdf_bytes, parse_calls, tmp_path, monkeypatch
):
    monkeypatch.setenv("DOCUMA_GOOGLE_DRIVE_ACCESS_TOKEN", "fixture-token-first")
    media, checks = [], []
    permissions = {"download": True}

    class Response(BytesIO):
        def getheader(self, name, default=None):
            return default

        def read1(self, length=-1):
            return self.read(length)

    @contextmanager
    def transport(url, headers, deadline, **kwargs):
        url_parts = urlsplit(url)
        media_request = parse_qs(url_parts.query).get("alt") == ["media"]
        if media_request:
            media.append(url)
            payload = pdf_bytes
        else:
            checks.append(url)
            payload = json.dumps(
                {
                    "name": "fixture.pdf",
                    "mimeType": "application/pdf",
                    "capabilities": {"canDownload": permissions["download"]},
                    "headRevisionId": "fixtureHead",
                    "sha256Checksum": hashlib.sha256(pdf_bytes).hexdigest(),
                }
            ).encode("utf-8")
        yield Response(payload), url, SimpleNamespace(sock=None)

    monkeypatch.setattr(sources, "_response", transport)
    address = "https://drive.google.com/file/d/fake_file/view"
    assert fetch(address, tmp_path / "out")["status"] == "ok"
    again = fetch(address, tmp_path / "out")
    assert (
        again["source_cache"]["payload_bytes"] == 0
        and not again["source_cache"]["parse_executed"]
    )
    assert len(media) == len(parse_calls) == 1 and len(checks) == 2
    permissions["download"] = False
    assert (
        fetch(address, tmp_path / "out")["error"]["code"] == "DRIVE_DOWNLOAD_FORBIDDEN"
    )
    permissions["download"] = True
    monkeypatch.setenv("DOCUMA_GOOGLE_DRIVE_ACCESS_TOKEN", "different-fixture-token")
    isolated = fetch(address, tmp_path / "out")
    assert isolated["source_cache"]["parse_executed"] and len(media) == 2
    index = (cache_settings / "records.json").read_text(encoding="utf-8")
    assert "fixture-token-first" not in index and "different-fixture-token" not in index


def test_process_reuses_exports_and_search_sidecar(
    cache_settings, origin, parse_calls, tmp_path
):
    address, _ = origin
    args = {"keyword_provider": "ngram", "pdf_provider": "pymupdf"}
    first = process_document_tool(address + "/a", out=str(tmp_path / "a"), **args)
    second = process_document_tool(address + "/a", out=str(tmp_path / "b"), **args)
    assert first["status"] == second["status"] == "ok"
    assert not second["source_cache"]["parse_executed"]
    assert second["source_cache"]["payload_bytes"] == 0
    assert len(parse_calls) == 1
    for result in (first, second):
        directory = Path(result["output_path"]).parent
        assert directory.joinpath("documa.search.idx").is_file()
        assert directory.joinpath("pipeline_report.json").is_file()
        assert directory.joinpath("documa.rag.json").is_file()


def test_disabled_scope_has_no_cache_reads_or_writes(
    cache_settings, origin, parse_calls, tmp_path, monkeypatch
):
    address, _ = origin
    monkeypatch.delenv("DOCUMA_SOURCE_CACHE_SCOPE")
    for _ in range(2):
        result = fetch(address + "/a", tmp_path / "out")
        assert "source_cache" not in result
    assert not cache_settings.exists() and len(parse_calls) == 2


def test_cache_expiry_and_quota_do_not_keep_raw_bytes(
    cache_settings, origin, parse_calls, tmp_path, monkeypatch
):
    address, _ = origin
    first = fetch(address + "/a", tmp_path / "out")
    assert first["source_cache"]["parse_executed"]
    index = cache_settings / "records.json"
    state = json.loads(index.read_text(encoding="utf-8"))
    for record in state["records"].values():
        record["updated"] -= 10
    index.write_text(json.dumps(state), encoding="utf-8")
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_TTL_SECONDS", "3")
    expired = fetch(address + "/a", tmp_path / "out")
    assert (
        expired["source_cache"]["parse_executed"]
        and expired["source_cache"]["payload_bytes"] > 0
    )
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_MODE", "payload")
    monkeypatch.setenv("DOCUMA_SOURCE_CACHE_MAX_BYTES", "160")
    assert fetch(address + "/b", tmp_path / "other")["status"] == "ok"
    assert not list(cache_settings.rglob("*.pdf"))
    assert not json.loads(index.read_text(encoding="utf-8"))["records"]


def test_concurrent_writers_reuse_one_verified_output(
    cache_settings, origin, parse_calls, tmp_path
):
    address, state = origin
    with ThreadPoolExecutor(max_workers=2) as worker:
        futures = [
            worker.submit(fetch, address + "/a", tmp_path / name)
            for name in ("one", "two")
        ]
        results = [item.result(timeout=20) for item in futures]
    assert all(item["status"] == "ok" for item in results)
    assert sorted(item["source_cache"]["parse_executed"] for item in results) == [
        False,
        True,
    ]
    assert [item[1] for item in state["requests"]] == [200, 304]
    assert len(parse_calls) == 1

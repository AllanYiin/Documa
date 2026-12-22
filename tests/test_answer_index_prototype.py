"""Executable checks for the design experiment, independent of the private PCB corpus."""

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from documa.collections.collection_store import CollectionStore, pack_collection
from documa.core.serialization import block_from_plain_data


@pytest.fixture
def prototype(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from benchmarks.answer_index import prototype

    return prototype


def _block(text, i=1, **overrides):
    return {
        "id": f"raw-{i}",
        "page_number": 1,
        "type": "paragraph",
        "confidence": "high",
        "text": {"raw_text": text, "normalized_text": text.casefold()},
        **overrides,
    }


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "legacy"
    root.mkdir()
    registry = []
    for name, texts in [
        (
            "a",
            [
                "😀 a printed circuit board (PCB)",
                "額定電壓：3.3 V",
                "問：保固多久？\n答：兩年",
                "Power Distribution Network (PDN)",
                "高度 = 2 mm",
                "高度 = 5 mm",
            ],
        ),
        ("b", ["power delivery network (PDN)", "額定電壓：5 V"]),
    ]:
        blocks = [_block(t, i) for i, t in enumerate(texts)]
        data = {
            "id": name,
            "parser": "pymupdf",
            "source_name": name + ".pdf",
            "ir_version": "0.2",
            "pages": [{"page_number": 1, "id": "p1", "width": 10, "height": 10, "blocks": blocks}],
            "document_blocks": [
                {
                    "id": "db_" + name + "_" + b["id"],
                    "type": "paragraph",
                    "source_block_ids": [b["id"]],
                    "page_refs": [1],
                }
                for b in blocks
            ],
        }
        path = root / "documents" / name / "documa.ir.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        registry.append(
            {
                "document_id": name,
                "ir_document_id": name,
                "status": "active",
                "source_name": data["source_name"],
                "ir_path": path.relative_to(root).as_posix(),
            }
        )
    (root / "registry.json").write_text(json.dumps({"documents": registry}), encoding="utf-8")
    target = tmp_path / "collection.sqlite3"
    pack_collection(root, target)
    with CollectionStore.open(target, read_only=False) as packed:
        yield packed


def test_verbatim_scope_and_conflicts(store, prototype):
    index = prototype.FactIndex(store)
    with index.snapshot() as ask:
        answer = ask("What does PCB stand for?", ("a",))
        assert answer["answer"] == "printed circuit board"
        cite = answer["citation"]
        assert cite["source_block_id"] == "raw-0"
        assert cite["quote"] == "😀 a printed circuit board (PCB)"[cite["start_char"] : cite["end_char"]]
        assert cite["quote"] == "printed circuit board (PCB)"
        assert ask("額定電壓的值是多少？", ("a",))["answer"] == "3.3 V"
        assert ask("額定電壓是多少？", ("b",))["answer"] == "5 V"
        assert ask("保固多久？", ("a",))["answer"] == "兩年"
        assert ask("保固多久？", ("b",))["answer"] == "不知道"
        for q in ("額定電壓是多少？", "PDN 的全稱是什麼？", "高度是多少？"):
            assert ask(q, ("a", "b"))["reason"] == "conflict"
        assert ask("高度是多少？", ("a",))["reason"] == "conflict"
        assert ask("額定功率是多少？", ("a",))["reason"] == "no_evidence"
        assert ask("如何提高額定電壓？", ("a",))["reason"] == "unsupported_question"
        assert ask("額定電壓是多少？", ())["code"] == "invalid_scope"
        assert ask("額定電壓是多少？", ("a", "missing"))["code"] == "invalid_scope"
    with pytest.raises(RuntimeError, match="closed"):
        ask("保固多久？", ("a",))


def test_fact_index_rebuilds_offline_without_model_dependencies(store, prototype, monkeypatch):
    from documa.search import hnsw, retrievers
    from documa.search.e5 import E5Encoder

    def unexpected_call(*args, **kwargs):
        pytest.fail("Fact indexing or lookup attempted network, subprocess or vector retrieval")

    monkeypatch.setattr(E5Encoder, "__init__", unexpected_call)
    monkeypatch.setattr(retrievers, "request_candidates", unexpected_call)
    monkeypatch.setattr(hnsw, "vectorize", unexpected_call)
    monkeypatch.setattr(hnsw, "search", unexpected_call)
    monkeypatch.setattr(socket.socket, "connect", unexpected_call)
    monkeypatch.setattr(socket.socket, "connect_ex", unexpected_call)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected_call)
    monkeypatch.setattr(subprocess, "Popen", unexpected_call)
    for module in ("openai", "anthropic", "ollama", "llama_cpp", "transformers", "onnxruntime", "torch"):
        monkeypatch.setitem(sys.modules, module, None)

    first = prototype.FactIndex(store)
    rebuilt = prototype.FactIndex(store)
    assert first.postings == rebuilt.postings
    assert rebuilt.ask("額定電壓是多少？", ("a",))["answer"] == "3.3 V"
    assert rebuilt.ask("額定功率是多少？", ("a",))["answer"] == "不知道"


def test_update_delete_never_serve_stale_facts(store, prototype):
    index = prototype.FactIndex(store)
    payload = store.export_ir("a")
    payload["pages"][0]["blocks"][1] = _block("額定電壓：12 V", 1)
    store.put_document({"document_id": "a", "source_name": "a.pdf", "ir_document_id": "a"}, payload)
    request = ("額定電壓是多少？", ("a",))
    assert index.ask(*request) == {"status": "error", "code": "stale_index", "answer": None}
    updated = prototype.FactIndex(store)
    assert updated.ask(*request)["answer"] == "12 V"
    store.delete_document("a")
    assert updated.ask(*request)["code"] == "stale_index"
    assert prototype.FactIndex(store).ask(*request)["code"] == "invalid_scope"


def test_paired_replay_checks_gold_and_rejects_wrong_answers(store, prototype, monkeypatch):
    from benchmarks.answer_index import replay

    items = [
        ("direct", ("What does PCB stand for?", ("a",)), ["printed circuit board", 1]),
        ("unknown", ("PDN 的全名是什麼？", ("a", "b")), ["conflict"]),
        ("other_answerable", ("What is the rated voltage?", ("a",)), ["3.3 V", 1]),
    ]
    monkeypatch.setattr(replay, "cases", lambda store: items)
    report = replay.replay(store, 2)
    assert report["quality"]["direct"]["reference"]["correct"] == 1
    assert report["quality"]["unknown"]["index"]["correct"] == 1
    assert report["timings"]["batch"]["index"]["n"] == 2
    items[0][2][0] = "wrong"
    with pytest.raises(RuntimeError):
        replay.replay(store, 1)


@pytest.mark.parametrize(
    "raw, options",
    [
        ("Power Distribution Network (PDN)", {"confidence": "low"}),
        ("Power Distribution Network (PDN)", {"metadata": {"ocr": True}}),
        ("Power Distribution Network (PDN)", {"type": "table"}),
        (
            "Partial Element Equivalent\nCircuit (PEEC)",
            {"metadata": {"reading_order": {"rule": "fallback_row_major"}}},
        ),
        ("not a Power Distribution Network (PDN)", {}),
        ("Power Distribution Network (PCB)", {}),
        ("The hypothetical board (voltage = 3 V)", {}),
        ("額定電壓 = 3.3 V ± 5%", {}),
        ("額定電壓 = 3.3 V/mm", {}),
        ("Power (voltage = 1,000 V)", {}),
        ("溫度 = 20–24 °C", {}),
        ("電壓 = 3 V", {"metadata": {"equation": {"complete": False}}}),
    ],
)
def test_reject_unreliable_or_incomplete_sources(prototype, raw, options):
    assert not list(prototype.extract("document", block_from_plain_data(_block(raw, **options))))


def test_value_and_offsets_in_parenthesized_fields(prototype):
    text = "🧪 board (thickness tcu = 0.0175 mm, nominal loss tangent tgδ = 0.02)."
    facts = list(prototype.extract("a", block_from_plain_data(_block(text))))
    assert [f.value for f in facts] == ["0.0175 mm", "0.02"]
    assert all(text[f.start_char : f.end_char] == f.quote for f in facts)


def _replace_text(store, document, *texts):
    payload = store.export_ir(document)
    payload["pages"][0]["blocks"] = [_block(text, i) for i, text in enumerate(texts)]
    payload["document_blocks"] = [
        {
            "id": f"db_{document}_raw-{i}",
            "type": "paragraph",
            "source_block_ids": [f"raw-{i}"],
            "page_refs": [1],
        }
        for i in range(len(texts))
    ]
    store.put_document(
        {"document_id": document, "source_name": document + ".pdf", "ir_document_id": document}, payload
    )


def test_bidirectional_glossary_and_scoped_material(store):
    from documa.collections.answer_index import FactIndex

    _replace_text(
        store,
        "a",
        "測試板 FR-4 基板(標稱相對介電常數 = 4.1)",
        "FR5 dielectric(nominal relative permittivity εr = 5.8)",
        "其中 J 表示共模增益。",
        "切換頻率：800 kHz",
    )
    index = FactIndex(store, aliases=[("switching frequency", "切換頻率", "frecuencia de conmutación")])
    with index.snapshot() as ask:
        assert ask("What is the FR4 nominal relative permittivity?", ("a",))["answer"] == "4.1"
        assert ask("FR5 的標稱相對介電常數是多少？", ("a",))["answer"] == "5.8"
        assert ask("標稱相對介電常數是多少？", ("a",))["reason"] == "conflict"
        assert ask("測試板 FR5 的標稱相對介電常數是多少？", ("a",))["reason"] == "no_evidence"
        assert ask("What symbol represents the common-mode gain?", ("a",))["answer"] == "J"
        assert ask("Convert switching frequency to MHz", ("a",))["answer"] == "0.8 MHz"
        assert ask("frecuencia de conmutación 是多少？", ("a",))["answer"] == "800 kHz"
        assert ask("What is the maximum switching frequency?", ("a",))["status"] == "unknown"
    with pytest.raises(ValueError, match="ambiguous"):
        FactIndex(store, aliases=[("speed", "額定電壓")])


def test_comparison_and_two_cited_premises(store):
    from documa.collections.answer_index import FactIndex

    _replace_text(store, "a", "input voltage = 5 V", "輸出電壓：3300 mV", "height = 2 mm")
    _replace_text(store, "b", "額定電壓：1.2 V")
    index = FactIndex(store)
    with index.snapshot() as ask:
        result = ask("輸入電壓與輸出電壓相差多少？", ("a",))
        assert result["answer"] == "1700 mV"
        assert result["citation"]["quote"] == "input voltage = 5 V"
        assert result["second_citation"]["quote"] == "輸出電壓：3300 mV"
        assert (
            ask("What is the difference between output voltage and input voltage?", ("a",))["answer"]
            == "1.7 V"
        )
        assert ask("輸出電壓是否至少 3.3 V？", ("a",))["answer"] == "是"
        assert ask("輸出電壓是否大於 3.3 V？", ("a",))["answer"] == "否"
        assert ask("輸出電壓是否大於 3.3 mV？", ("a",))["answer"] == "是"
        assert ask("輸出電壓是否大於 3.3 MV？", ("a",))["answer"] == "否"
        assert ask("輸出電壓是否大於 3.3 mA？", ("a",))["reason"] == "incompatible_unit"
        assert ask("height 與輸出電壓相差多少？", ("a",))["reason"] == "incompatible_unit"
        assert ask("輸入電壓與額定電壓相差多少？", ("a", "b"))["reason"] == "different_documents"
        assert ask("輸入電壓與額定電壓相差多少？", ("a",))["reason"] == "no_evidence"
        assert ask("", ("a",))["code"] == "invalid_question"
        assert ask("height 是多少？", "a")["code"] == "invalid_scope"


def test_direction_and_conditions_are_required_for_causal_answers(store):
    from documa.collections.answer_index import FactIndex

    _replace_text(
        store,
        "a",
        "由於散熱不足，導致過熱。",
        "Vibration causes fatigue.",
        "Sensors show a phase shift due to interference, thus leading to drift even with constant temperature.",
        "Vibration does not cause failure.",
    )
    aliases = [
        ("overheating", "過熱"),
        ("fatigue", "疲勞"),
        ("drift", "漂移"),
        ("constant temperature", "恆溫"),
    ]
    index = FactIndex(store, aliases=aliases)
    with index.snapshot() as ask:
        assert ask("What causes overheating?", ("a",))["answer"] == "散熱不足"
        assert ask("什麼導致疲勞？", ("a",))["answer"] == "Vibration"
        assert ask("What causes vibration?", ("a",))["status"] == "unknown"
        assert ask("What causes failure?", ("a",))["status"] == "unknown"
        assert ask("What causes drift?", ("a",))["status"] == "unknown"
        assert ask("Why does drift occur with constant voltage?", ("a",))["status"] == "unknown"
        result = ask("Why does drift occur even with constant temperature?", ("a",))
        assert result["answer"] == "interference"
        assert result["derivation"]["intermediate"] == "phase shift"


def test_synthetic_methods_and_counterexamples(store):
    from documa.collections.answer_index import FactIndex

    _replace_text(
        store,
        "a",
        "We propose a filtering algorithm based on robust regression.",
        "This is not a filtering algorithm based on averaging.",
        "Here p denotes the pressure.",
        "where he is the lead author.",
        "Sensor (nominal relative permittivity εr = 3.7)",
    )
    index = FactIndex(store, aliases=[("filtering algorithm", "濾波演算法"), ("pressure", "壓力")])
    with index.snapshot() as ask:
        assert ask("濾波演算法採用哪種方法？", ("a",))["answer"] == "robust regression"
        assert ask("壓力的符號為何？", ("a",))["answer"] == "p"
        assert ask("What symbol represents the lead author?", ("a",))["status"] == "unknown"
        assert ask("nominal relative permittivity εR 是多少？", ("a",))["status"] == "unknown"
        assert ask("FR4 的標稱相對介電常數是多少？", ("a",))["status"] == "unknown"


def test_local_bilingual_definition_joins_only_inside_its_document(store, prototype):
    from benchmarks.answer_index.replay import reference

    _replace_text(
        store,
        "a",
        "術語：喚醒延遲（wake latency）",
        "wake latency = 25 ms",
        "Term: sampling period (取樣週期)",
        "取樣週期：400 µs",
    )
    _replace_text(store, "b", "wake latency = 42 ms")
    index = prototype.FactIndex(store)
    question = "喚醒延遲是否小於 0.03 s？"
    result = index.ask(question, ("a", "b"))
    assert result["answer"] == "是"
    assert result["citation"]["quote"] == "wake latency = 25 ms"
    assert result["alias_citation"]["quote"] == "術語：喚醒延遲（wake latency）"
    assert index.ask(question, ("b",))["status"] == "unknown"
    assert index.ask("Convert sampling period to ms", ("a",))["answer"] == "0.4 ms"
    with store.connection() as conn:
        assert reference(store, conn, index.generation, question, ("a",)) == result
    _replace_text(store, "b", "術語：喚醒延遲（startup time）", "startup time = 42 ms")
    assert index.ask(question, ("a", "b"))["code"] == "stale_index"
    assert prototype.FactIndex(store).ask(question, ("a", "b"))["reason"] == "conflict"


def test_revision_changes_in_an_independent_process(store, prototype):
    import os
    from concurrent.futures import ThreadPoolExecutor

    with prototype.FactIndex(store) as index:
        request = ("額定電壓是多少？", ("a",))
        if sys.platform == "win32":
            assert index.revision_check == "windows_rollback_probe"
        with ThreadPoolExecutor(max_workers=4) as executor:
            assert all(
                r["answer"] == "3.3 V" for r in executor.map(lambda _: index.ask(*request), range(100))
            )
        code = "from documa.collections.collection_store import CollectionStore; import sys; CollectionStore.open(sys.argv[1],read_only=False).delete_document('a')"
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        subprocess.run([sys.executable, "-c", code, str(store.path)], env=env, check=True)
        assert index.ask(*request)["code"] == "stale_index"
        assert index.ask_batch([request])[0]["code"] == "stale_index"


def test_revision_probe_declines_wal_and_can_release_file(store, prototype):
    with prototype.FactIndex(store) as index:
        index.close()
        assert index.revision_check == "sqlite"
        assert index.ask("額定電壓是多少？", ("a",))["answer"] == "3.3 V"
    store.close()
    with store.connection(write=True) as conn:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    with prototype.FactIndex(store) as index:
        assert index.revision_check == "sqlite"
        store.delete_document("a")
        assert index.ask("額定電壓是多少？", ("a",))["code"] == "stale_index"


def test_explicit_links_keep_all_sources(store, prototype):
    _replace_text(
        store,
        "a",
        "讀取延遲（read latency）",
        "where T is the read latency.",
        "T = 5 ms",
        "Power loss causes shutdown.",
        "shutdown causes downtime.",
    )
    with prototype.FactIndex(store) as index:
        r = index.ask("讀取延遲換算成 µs 是多少？", ("a",))
        assert r["answer"] == "5000 µs"
        assert [r[k]["source_block_id"] for k in ("alias_citation", "binding_citation", "citation")] == [
            "raw-0",
            "raw-1",
            "raw-2",
        ]
        r = index.ask("What is the upstream cause of downtime?", ("a",))
        assert r["answer"] == "Power loss" and r["derivation"]["intermediate"] == "shutdown"
        assert r["second_citation"]["source_block_id"] == "raw-4"
        assert index.ask("What is the upstream cause of shutdown?", ("a",))["status"] == "unknown"
        assert index.ask("What causes downtime?", ("a",))["answer"] == "shutdown"


def test_link_ambiguity_reversal_and_document_scope(store, prototype):
    _replace_text(store, "a", "Capacity is denoted by Cp.", "Cp = 220 mL", "pressure causes rupture.")
    _replace_text(store, "b", "heat causes pressure.", "Capacity is denoted by Dp.", "Dp = 240 mL")
    with prototype.FactIndex(store) as index:
        assert index.ask("Capacity 是多少？", ("a",))["answer"] == "220 mL"
        assert index.ask("Capacity 是多少？", ("a", "b"))["reason"] == "conflict"
        assert index.ask("What is the upstream cause of rupture?", ("a", "b"))["status"] == "unknown"


def test_prose_slots_require_matching_words_and_abstain_on_conflicts(store, prototype):
    _replace_text(
        store,
        "a",
        "Mira founded Sunfield in 1987. The gallery opened in Oslo.",
        "The museum holds 350 paintings.",
        "The archive opened in 1940.",
    )
    _replace_text(store, "b", "The archive opened in 1980.")
    with prototype.FactIndex(store) as index:
        for question, expected in [
            ("Who founded Sunfield?", "Mira"),
            ("When did Mira found Sunfield?", "1987"),
            ("How many paintings does the museum hold?", "350"),
            ("Where did the gallery open?", "Oslo"),
        ]:
            result = index.ask(question, ("a",))
            assert result["answer"] == expected and expected in result["citation"]["quote"]
        assert index.ask("When did the gallery close?", ("a",))["status"] == "unknown"
        assert index.ask("When did the archive open?", ("a", "b"))["reason"] == "conflict"
        assert index.ask("How many sculptures does the museum hold?", ("a",))["status"] == "unknown"


def test_probe_rollbacks_and_search_generation_invalidation(store, prototype):
    request = ("額定電壓是多少？", ("a",))
    with prototype.FactIndex(store) as index:
        with store.connection(write=True) as writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("UPDATE packed_header SET generation=generation+1")
            assert index.ask(*request)["answer"] == "3.3 V"
            writer.rollback()
        assert index.ask(*request)["answer"] == "3.3 V"
        with store.connection(write=True) as writer:
            with writer:
                writer.execute("UPDATE collections SET generation='different-generation'")
        assert index.ask(*request)["code"] == "stale_index"


def test_blind_scoring_does_not_reward_bad_citations_or_errors(prototype):
    from benchmarks.answer_index.blind import outcome

    ref = [{"text": "Oslo", "answer_start": 8}]
    answer = {
        "status": "answered",
        "answer": "Oslo",
        "citation": {
            "document_id": "a",
            "source_block_id": "b0",
            "page": 1,
            "start_char": 0,
            "end_char": 4,
            "quote": "Oslo",
        },
    }
    assert outcome(answer, "a", ["Oslo or Oslo"], ref) == "wrong"
    assert outcome(answer, "a", ["Oslo or Oslo"], []) == "false_answer"
    assert outcome({"status": "error"}, "a", ["Oslo or Oslo"], []) == "error_unknown"
    assert outcome({"status": "unknown"}, "a", ["Oslo or Oslo"], ref) == "missed"

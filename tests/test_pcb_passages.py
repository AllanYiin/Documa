"""Optional replay against the six original editions in a user-supplied Collection."""

import os

import pytest

from documa.interfaces import query_passages_tool

STORE = os.environ.get("DOCUMA_PCB_STORE")
pytestmark = pytest.mark.skipif(not STORE, reason="Set DOCUMA_PCB_STORE for the six-paper replay")

PRIME = "doc-f7449dc661ab21b2"
COMPONENT = "doc-f32523446808a6e7"
MODUPLACE = "doc-bf63d929a6e90057"
WORLD = "doc-8db8d11db48a7db3"
ROUTE = "doc-482aa9a93a3ebdf2"
DEEP = "doc-fec38c69bc2fa479"

# One independently identified passage per question, in the original order.
# Expected page and text are assertions, never search terms or ranking hints.
CASES = [
    (PRIME, "paired audit", 10, "44.1%"),
    (PRIME, "tampering", 12, "F.Fab"),
    (PRIME, "rollback", 12, "12 DRC errors"),
    (COMPONENT, "TEWL", 2, "bounding box"),
    (COMPONENT, "centroid", 2, "Top-K(s)"),
    (COMPONENT, "U26", 3, "3877"),
    (MODUPLACE, "MCG", 3, "adjacent"),
    (MODUPLACE, "equivalence", 4, "cosine similarity"),
    (MODUPLACE, "ablation", 6, "41.5%"),
    (WORLD, "horizon", 31, "D1-500"),
    (WORLD, "breadth", 20, "3:1"),
    (WORLD, "auto-completion", 7, "0.94"),
    (ROUTE, "transition region", 7, "midpoint"),
    (ROUTE, "patch", 8, "snapshot"),
    (ROUTE, "USB", 30, "36.49"),
    (DEEP, "meanders", 13, "0.61"),
    (DEEP, "solder", 12, "0.33"),
    (DEEP, "staggered vias", 13, "crossed alone"),
]


def compact(value):
    # PDF text extraction can omit whitespace between lines and table cells.
    return "".join(value.split())


def passages(doc, term, page=None):
    offset = 0
    generation = None
    seen = set()
    while offset is not None:
        result = query_passages_tool(STORE, term, document_id=doc, page=page, offset=offset)
        assert result["status"] == "ok", result
        generation = generation or result["generation"]
        assert generation == result["generation"]
        for item in result["evidence"]:
            assert item["document_id"] == doc and item["block_id"] and item["source"]
            assert item["block_id"] not in seen
            seen.add(item["block_id"])
            if page is not None:
                assert page in item["page_refs"]
            if not item["truncated"]:
                yield item
        next_offset = result["next_offset"]
        assert next_offset is None or next_offset > offset
        offset = next_offset


@pytest.mark.parametrize("doc,term,page,fragment", CASES)
def test_case_passages(doc, term, page, fragment):
    assert any(
        page in item["page_refs"] and compact(fragment) in compact(item["content"])
        for item in passages(doc, term)
    )


def test_rollback_outcome_continues_on_next_page():
    assert any("one DRC error" in item["content"] for item in passages(PRIME, "collision", page=13))


@pytest.mark.parametrize("page,baseline,ablation", [
    (29, ("PPO0.86", "165.4"), ("PPO (w/o finish)0.94", "224.1")),
    (30, ("PPO0.68", "164.9"), ("PPO (w/o finish)0.81", "262.7")),
])
def test_baseline_and_ablation_stay_in_their_own_protocol(page, baseline, ablation):
    rows = [compact(item["content"]) for item in passages(WORLD, "PPO", page)]
    for label, length in (baseline, ablation):
        assert any(compact(label) in row and length in row for row in rows)

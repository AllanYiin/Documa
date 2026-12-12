import hashlib
import json
from collections import Counter

import pytest

try:
    from tools import stage12_public_gold as gold
except ModuleNotFoundError:
    from native.pdf.tools import stage12_public_gold as gold


def annotation(annotation_id, category, box, **extra):
    x0, y0, x1, y1 = box
    return {
        "anno_id": annotation_id, "category_type": category,
        "poly": [x0, y0, x1, y0, x1, y1, x0, y1], **extra,
    }


def bbox(values):
    return dict(zip(("x0", "y0", "x1", "y1"), values))


def test_chunkr_layout_candidates_do_not_imply_reading_order():
    data = {
        "categories": [{"id": 1, "name": "Title"}, {"id": 2, "name": "Text Block"}],
        "images": [{"id": 9}],
        "annotations": [
            {"id": 10, "image_id": 9, "category_id": 2, "bbox": [60, 20, 30, 30]},
            {"id": 11, "image_id": 9, "category_id": 1, "bbox": [5, 0, 90, 10]},
            {"id": 12, "image_id": 9, "category_id": 2, "bbox": [10, 23, 30, 30]},
        ],
    }
    assert gold.chunkr_layouts(data)["spanning_title_candidate_page_ids"] == [9]
    assert gold.chunkr_layouts(data)["reading_order_gold"] == "unverified"
    data["annotations"][1]["bbox"] = [5, 0, 35, 10]
    assert gold.chunkr_layouts(data)["spanning_title_candidate_page_ids"] == []


def test_pdf_page_score_counts_missing_table_and_requires_both_link_endpoints():
    pytest.importorskip("lxml")
    ref = {
        "page_info": {"width": 200, "height": 100},
        "layout_dets": [
            annotation(1, "table", (100, 5, 190, 45),
                       html="<table><thead><tr><th>C</th></tr></thead></table>"),
            annotation(2, "figure", (10, 10, 70, 50)),
            annotation(3, "figure_caption", (5, 60, 80, 75)),
            annotation(4, "table", (100, 55, 190, 85), html="<table><tr><td>D</td></tr></table>"),
        ],
        "extra": {"relation": [{"relation": "parent_son", "source_anno_id": 2, "target_anno_id": 3}]},
    }
    page = {
        "geometry": {
            "display_bounds": bbox((0, 0, 200, 100)),
            "layout_to_display": {"a": 0, "b": 1, "c": -1, "d": 0, "e": 200, "f": 0},
        },
        "tables": [{
            "id": "table", "bbox": bbox((5, 10, 45, 100)), "rows": 1,
            "cells": [{"row": 0, "column": 0, "row_span": 1, "column_span": 1}],
        }],
        "image_placements": [
            {"id": "figure", "bbox": bbox((10, 130, 50, 190)), "source_node_ids": ["node"]},
            {"id": "artifact", "artifact": True},
        ],
        "semantic_nodes": [{"id": "node", "role": "caption", "bbox": bbox((60, 120, 75, 195))}],
    }

    class UnitScorer:
        def evaluate(self, predicted, expected):
            assert '<td rowspan="1" colspan="1">' in predicted
            assert "<tr><td>C</td></tr>" in expected
            return 1.0

    totals = Counter()
    gold.score_page(ref, page, UnitScorer(), totals)
    assert totals["table_tp"] == totals["table_fn"] == totals["figure_tp"] == 1
    assert totals["teds_sum"] / totals["teds_expected"] == 0.5
    assert gold.measured(totals, "caption_link")["f1"] == 1.0

    page["semantic_nodes"][0]["bbox"] = bbox((0, 0, 2, 2))
    totals = Counter()
    gold.score_page(ref, page, UnitScorer(), totals)
    assert totals["caption_link_tp"] == 0
    assert totals["caption_link_fp"] == totals["caption_link_fn"] == 1

    page["semantic_nodes"][0]["role"] = "figure"
    totals = Counter()
    gold.score_page(ref, page, UnitScorer(), totals)
    assert totals["caption_link_fp"] == 0
    assert totals["caption_link_fn"] == 1


def test_pair_manifest_rejects_changed_pdf_and_masked_reference(tmp_path):
    pdf = tmp_path / "sample.pdf"
    pdf.write_bytes(b"pdf bytes isolated from CLI")
    path = tmp_path / "pairs.json"
    path.write_text(json.dumps({
        "omnidocbench_sha256": gold.OMNI_SHA,
        "pages": [{
            "image": "example.jpg", "pdf": pdf.name, "pdf_page": 1,
            "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        }],
    }), encoding="utf-8")
    pages = {"example.jpg": {"layout_dets": []}}
    assert list(gold.registered_pairs(path, pages)) == [(pages["example.jpg"], pdf, 1)]
    pages["example.jpg"]["layout_dets"] = [{"category_type": "table_mask"}]
    with pytest.raises(ValueError, match="masked"):
        list(gold.registered_pairs(path, pages))
    pages["example.jpg"]["layout_dets"] = []
    pdf.write_bytes(b"different bytes")
    with pytest.raises(ValueError, match="SHA-256"):
        list(gold.registered_pairs(path, pages))

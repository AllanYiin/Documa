#!/usr/bin/env python3
"""Audit public Stage 12 annotations and score explicitly paired native PDF pages."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import subprocess
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

OMNI_SHA = "a45cd84b04ad8b793e775089640e6b681209abea33ead54c1828ddca35fae496"
CHUNKR_SHA = "93974a16cb43a44656f293b933abd1a713d2bff2bfa71cd7b74987edb26bdbfa"
TEDS_SHA = "5694f070d87ffb0a919b326ec293abb70fd9eae00b3a1dc00983dd4e8b20216e"
MIN_IOU = 0.5
TABLE_THRESHOLD = 0.90
IMAGE_THRESHOLD = 0.95
CAPTION_LINK_RULES = {"stage5b_tagged_figure_caption_v1", "stage5b_geometry_caption_v1"}
Box = tuple[float, float, float, float]


def checked_json(path: Path, expected_sha: str):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha:
        raise ValueError(f"{path.name}: expected SHA-256 {expected_sha}")
    return json.loads(data)


def box_from_points(points) -> Box:
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def omni_box(annotation) -> Box:
    poly = annotation["poly"]
    return box_from_points(zip(poly[::2], poly[1::2]))


def area(box: Box) -> float:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def intersection(left: Box, right: Box) -> float:
    return area((
        max(left[0], right[0]), max(left[1], right[1]),
        min(left[2], right[2]), min(left[3], right[3]),
    ))


def iou(left: Box, right: Box) -> float:
    overlap = intersection(left, right)
    return overlap / (area(left) + area(right) - overlap) if overlap else 0.0


def match_boxes(gold: dict, predicted: dict) -> dict:
    """Match one-to-one in descending IoU, with stable ID tie breaks."""
    edges = []
    for gold_id, gold_box in gold.items():
        for predicted_id, predicted_box in predicted.items():
            if predicted_box is None:
                continue
            overlap = iou(gold_box, predicted_box)
            if overlap >= MIN_IOU:
                edges.append((-overlap, gold_id, predicted_id))
    matches = {}
    used = set()
    for _, gold_id, predicted_id in sorted(edges):
        if gold_id not in matches and predicted_id not in used:
            matches[gold_id] = predicted_id
            used.add(predicted_id)
    return matches


def omni_gold(page):
    by_type = {kind: {} for kind in ("table", "figure", "figure_caption")}
    for annotation in page["layout_dets"]:
        category = annotation["category_type"]
        if category in by_type and not annotation.get("ignore", False):
            by_type[category][annotation["anno_id"]] = annotation
    links = {
        (relation["source_anno_id"], relation["target_anno_id"])
        for relation in (page.get("extra") or {}).get("relation", [])
        if relation.get("relation", relation.get("relation_type")) == "parent_son"
        and relation["source_anno_id"] in by_type["figure"]
        and relation["target_anno_id"] in by_type["figure_caption"]
    }
    return by_type, links


def chunkr_layouts(data):
    """Identify spanning-title candidates without deriving order from COCO IDs."""
    categories = {item["id"]: item["name"] for item in data["categories"]}
    by_page = defaultdict(list)
    for annotation in data["annotations"]:
        x, y, width, height = annotation["bbox"]
        by_page[annotation["image_id"]].append(
            (categories[annotation["category_id"]], (x, y, x + width, y + height))
        )
    candidates = []
    for page in data["images"]:
        page_id = page["id"]
        blocks = by_page[page_id]
        titles = [box for category, box in blocks if category == "Title"]
        body = [box for category, box in blocks if category == "Text Block"]
        for left, right in combinations(sorted(body), 2):
            if left[2] >= right[0] or min(left[3], right[3]) <= max(left[1], right[1]):
                continue
            left_center = (left[0] + left[2]) / 2
            right_center = (right[0] + right[2]) / 2
            if any(
                title[0] <= left_center < right_center <= title[2]
                and title[3] <= min(left[1], right[1])
                for title in titles
            ):
                candidates.append(page_id)
                break
    return {
        "pages": len(data["images"]),
        "boxes": len(data["annotations"]),
        "spanning_title_candidate_page_ids": candidates,
        "reading_order_gold": "unverified",
    }


def project_to_reference(geometry, width, height):
    bounds = geometry["display_bounds"]
    display_width = bounds["x1"] - bounds["x0"]
    display_height = bounds["y1"] - bounds["y0"]
    if not math.isclose(display_width / display_height, width / height, rel_tol=0.01):
        raise ValueError("PDF display page and annotated image aspect ratios differ")
    matrix = geometry["layout_to_display"]

    def project(bbox):
        if bbox is None:
            return None
        return box_from_points(
            (
                (x * matrix["a"] + y * matrix["c"] + matrix["e"] - bounds["x0"])
                * width / display_width,
                (x * matrix["b"] + y * matrix["d"] + matrix["f"] - bounds["y0"])
                * height / display_height,
            )
            for x in (bbox["x0"], bbox["x1"])
            for y in (bbox["y0"], bbox["y1"])
        )

    return project


def table_html(table):
    rows = [[] for _ in range(table["rows"])]
    cells = sorted(table["cells"], key=lambda cell: (cell["row"], cell["column"]))
    for cell in cells:
        rows[cell["row"]].append(
            f'<td rowspan="{cell["row_span"]}" colspan="{cell["column_span"]}"></td>'
        )
    return "<table>" + "".join(f"<tr>{''.join(row)}</tr>" for row in rows) + "</table>"


def gold_table_html(value):
    from lxml import etree, html

    document = html.document_fromstring(value)
    tables = document.xpath("/html/body//table[not(ancestor::table)]")
    if len(tables) != 1 or not tables[0].xpath(".//tr"):
        raise ValueError("gold HTML must contain one top-level table with rows")
    table = tables[0]
    etree.strip_tags(table, "thead", "tbody", "tfoot")
    for header in table.iter("th"):
        header.tag = "td"
    return html.tostring(table, encoding="unicode")


def load_teds(path: Path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != TEDS_SHA:
        raise ValueError("unexpected OmniDocBench table_metric.py SHA-256")
    spec = importlib.util.spec_from_file_location("omnidocbench_table_metric", path)
    if spec is None or spec.loader is None:
        raise ValueError("unable to load OmniDocBench table_metric.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TEDS(structure_only=True)


def count_matches(totals, metric, matched, predicted, expected):
    totals.update({
        f"{metric}_tp": matched, f"{metric}_fp": predicted - matched,
        f"{metric}_fn": expected - matched,
    })


def score_page(reference, page, teds, totals):
    expected, expected_links = omni_gold(reference)
    info = reference["page_info"]
    project = project_to_reference(page["geometry"], info["width"], info["height"])
    tables = {item["id"]: item for item in page["tables"]}
    figures = {
        item["id"]: item for item in page["image_placements"] if not item.get("artifact", False)
    }
    nodes = {item["id"]: item for item in page["semantic_nodes"]}
    figure_sources = {
        (figure_id, node_id)
        for figure_id, item in figures.items()
        for node_id in item["source_node_ids"]
        if node_id in nodes
        and (nodes[node_id].get("role") == "caption" or item.get("rule_id") in CAPTION_LINK_RULES)
    }
    sources = {node_id for _, node_id in figure_sources}
    captions = {
        node_id: node for node_id, node in nodes.items()
        if node.get("role") == "caption" or node_id in sources
    }
    predictions = {"table": tables, "figure": figures, "figure_caption": captions}
    matches = {}
    for category in expected:
        truth = {key: omni_box(value) for key, value in expected[category].items()}
        detected = {key: project(value.get("bbox")) for key, value in predictions[category].items()}
        matches[category] = match_boxes(truth, detected)
        if category != "figure_caption":
            count_matches(totals, category, len(matches[category]), len(detected), len(truth))
    correctly_linked = sum(
        (matches["figure"].get(figure_id), matches["figure_caption"].get(caption_id))
        in figure_sources
        for figure_id, caption_id in expected_links
    )
    count_matches(totals, "caption_link", correctly_linked, len(figure_sources), len(expected_links))
    totals["teds_expected"] += len(expected["table"])
    for gold_id, predicted_id in matches["table"].items():
        prediction = table_html(tables[predicted_id])
        truth = gold_table_html(expected["table"][gold_id]["html"])
        score = teds.evaluate(
            f"<html><body>{prediction}</body></html>", f"<html><body>{truth}</body></html>"
        )
        if not math.isfinite(score):
            raise ValueError("TEDS-S returned a non-finite result")
        totals["teds_sum"] += score


def measured(totals, metric):
    tp, fp, fn = (totals[f"{metric}_{suffix}"] for suffix in ("tp", "fp", "fn"))
    precision = tp / (tp + fp) if tp + fp else (0.0 if fn else None)
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def registered_pairs(path, annotated_pages):
    manifest = json.loads(path.read_bytes())
    if manifest.get("omnidocbench_sha256") != OMNI_SHA or not manifest.get("pages"):
        raise ValueError("pair manifest must identify the pinned OmniDocBench dataset and its pages")
    gold_seen, native_seen = set(), set()
    for entry in manifest["pages"]:
        image = entry["image"]
        number = entry["pdf_page"]
        digest = entry["pdf_sha256"]
        key = (digest, number)
        if image not in annotated_pages or image in gold_seen or key in native_seen:
            raise ValueError("pair manifest contains an unknown or duplicate page")
        if type(number) is not int or number < 1:
            raise ValueError("pair manifest PDF page numbers must be one-based integers")
        reference = annotated_pages[image]
        if any(
            item["category_type"].endswith("_mask") or item.get("ignore", False)
            for item in reference["layout_dets"]
        ):
            raise ValueError("pair manifest includes a masked reference page")
        pdf = (path.parent / entry["pdf"]).resolve()
        file_hash = hashlib.sha256()
        with pdf.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                file_hash.update(chunk)
        if pdf.suffix.lower() != ".pdf" or file_hash.hexdigest() != digest:
            raise ValueError("pair manifest PDF SHA-256 mismatch")
        gold_seen.add(image)
        native_seen.add(key)
        yield reference, pdf, number


def score_native(omni, pairs_path, cli, teds):
    annotated_pages = {page["page_info"]["image_path"]: page for page in omni}
    totals = Counter()
    pages = 0
    for reference, pdf, number in registered_pairs(pairs_path, annotated_pages):
        result = subprocess.run(
            [str(cli.resolve()), "layout", str(pdf), "--json", "--pages", str(number)],
            check=True, capture_output=True, timeout=120,
        )
        layout = json.loads(result.stdout)
        if len(layout["pages"]) != 1 or layout["pages"][0]["page_number"] != number:
            raise ValueError("CLI did not return the registered page")
        score_page(reference, layout["pages"][0], teds, totals)
        pages += 1
    table = measured(totals, "table")
    figure = measured(totals, "figure")
    caption = measured(totals, "caption_link")
    teds_s = totals["teds_sum"] / totals["teds_expected"] if totals["teds_expected"] else None
    expected_figures = figure["tp"] + figure["fn"]
    expected_links = caption["tp"] + caption["fn"]
    checks = {
        "teds_s": (teds_s, TABLE_THRESHOLD),
        "figure_precision": (figure["precision"] if expected_figures else None, IMAGE_THRESHOLD),
        "figure_recall": (figure["recall"], IMAGE_THRESHOLD),
        "caption_link_f1": (caption["f1"] if expected_links else None, IMAGE_THRESHOLD),
    }
    gates = {
        key: ("BLOCKED" if score is None else "PASS" if score >= threshold else "FAIL")
        for key, (score, threshold) in checks.items()
    }
    status = "BLOCKED" if "BLOCKED" in gates.values() else "FAIL" if "FAIL" in gates.values() else "PASS"
    return {
        "status": status, "scope": "registered_visual_pages", "pages": pages,
        "table_detection": table, "teds_s": teds_s, "figure_regions": figure,
        "figure_caption_links": caption, "gates": gates,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--omni", type=Path, required=True)
    parser.add_argument("--chunkr", type=Path, required=True)
    parser.add_argument("--pairs", type=Path)
    parser.add_argument("--rust-cli", type=Path)
    parser.add_argument("--teds-module", type=Path)
    args = parser.parse_args()
    if any((args.pairs, args.rust_cli, args.teds_module)) and not all(
        (args.pairs, args.rust_cli, args.teds_module)
    ):
        parser.error("scoring requires --pairs, --rust-cli and --teds-module")
    try:
        omni = checked_json(args.omni, OMNI_SHA)
        chunkr = checked_json(args.chunkr, CHUNKR_SHA)
        counts = Counter()
        for page in omni:
            elements, links = omni_gold(page)
            counts.update({kind: len(items) for kind, items in elements.items()})
            counts["figure_caption_links"] += len(links)
        report = {
            "omnidocbench": {"sha256": OMNI_SHA, "pages": len(omni), **counts},
            "chunkr": {"sha256": CHUNKR_SHA, **chunkr_layouts(chunkr)},
            "visual_scores": {"status": "BLOCKED", "reason": "no registered PDF/image pairs"},
        }
        if args.pairs:
            report["visual_scores"] = score_native(
                omni, args.pairs, args.rust_cli, load_teds(args.teds_module)
            )
    except (OSError, ValueError, ImportError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2, allow_nan=False))
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[report["visual_scores"]["status"]] if args.pairs else 0


if __name__ == "__main__":
    raise SystemExit(main())

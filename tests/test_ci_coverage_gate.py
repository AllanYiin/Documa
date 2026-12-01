import runpy
from pathlib import Path
from xml.etree import ElementTree

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "coverage_gate.py"
gate = runpy.run_path(str(SCRIPT))
CHANGED_FILE = "src/documa/adapters/example.py"


def test_diff_counts_target_lines_only():
    diff = """diff --git a/src/documa/old.py b/src/documa/adapters/example.py
similarity index 96%
--- a/src/documa/old.py
+++ b/src/documa/adapters/example.py
@@ -1 +1,2 @@
-old()
+new()
+++ content beginning with plus signs
@@ -9,2 +9,0 @@
-remove()
-remove()
@@ -12,0 +12 @@
+last()
diff --git a/src/documa/data.txt b/src/documa/data.txt
--- a/src/documa/data.txt
+++ b/src/documa/data.txt
@@ -1 +1 @@
-old
+new
"""
    assert gate["changed_lines"](diff) == {CHANGED_FILE: {1, 2, 12}}


@pytest.fixture
def coverage_report(tmp_path):
    path = tmp_path / "coverage.xml"
    root = ElementTree.Element("coverage", {"branches-valid": "40"})
    for index, name in enumerate(gate["CORE_FILES"]):
        entry = ElementTree.SubElement(root, "class", filename=name)
        lines = ElementTree.SubElement(entry, "lines")
        covered, total = (35, 38) if not index else (1, 2)
        ElementTree.SubElement(lines, "line", {
            "number": "1", "hits": "1", "branch": "true", "condition-coverage": f"50% ({covered}/{total})",
        })
    entry = ElementTree.SubElement(root, "class", filename=CHANGED_FILE)
    lines = ElementTree.SubElement(entry, "lines")
    ElementTree.SubElement(lines, "line", number="1", hits="2")
    ElementTree.SubElement(lines, "line", number="12", hits="0")
    ElementTree.ElementTree(root).write(path, encoding="utf-8")
    return path


def test_report_excludes_non_executable_lines_and_sums_raw_branch_counts(coverage_report):
    result = gate["measure"](coverage_report, {CHANGED_FILE: {1, 2, 12}})
    assert result["changed_lines"] == {
        "covered": 1, "total": 2, "percent": 50.0, "minimum": 85, "status": "below_threshold",
    }
    assert result["missing_changed_lines"] == {CHANGED_FILE: [12]}
    assert result["core_branches"]["covered"] == 35 + len(gate["CORE_FILES"]) - 1
    assert result["core_branches"]["total"] == 38 + 2 * (len(gate["CORE_FILES"]) - 1)
    assert result["core_branches"]["status"] == "below_threshold"
    assert gate["measure"](coverage_report, {CHANGED_FILE: {2}})["changed_lines"]["status"] == "not_applicable"


def test_report_rejects_missing_evidence(coverage_report, tmp_path):
    with pytest.raises(ValueError, match="missing source files"):
        gate["measure"](coverage_report, {"src/documa/absent.py": {1}})
    with pytest.raises(OSError):
        gate["measure"](tmp_path / "absent.xml", {})


def test_gate_uses_unrounded_counts_for_threshold():
    assert gate["metric"](17, 20, 85)["status"] == "pass"
    assert gate["metric"](9, 10, 90)["status"] == "pass"
    assert gate["metric"](89999, 100000, 90)["status"] == "below_threshold"

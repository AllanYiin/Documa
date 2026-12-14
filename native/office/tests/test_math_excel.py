"""A05-A07: original values, cell identity, references and precedence."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from xml.sax.saxutils import escape

import jsonschema
import pytest
import rust_office
from math_samples import shared
from test_features import xlsx, cells, events, units

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures"
CASES = json.loads((FIX / "math/excel/faithful.json").read_text(encoding="utf-8"))


def formulas(*exprs):
    return xlsx("".join(
        f'<row r="{i}"><c r="A{i}"><f>{escape(expr)}</f><v>42</v></c></row>'
        for i, expr in enumerate(exprs, 1)
    ))


@pytest.mark.parametrize(("name", "addr", "latex"), [
    ("xls-formula.xls", "C2", r"\mathrm{A2}\cdot \mathrm{B2}"),
    ("xlsx-unicode-formula.xlsx", "D2", r"\mathrm{B2}\cdot \mathrm{C2}"),
])
@pytest.mark.parametrize("mode", ["formula_and_cached_value", "formula", "cached_value"])
def test_originals_and_gating(name, addr, latex, mode):
    source = FIX / name
    legacy = list(rust_office.open(source, formula_mode=mode))
    result = list(rust_office.open(source, formula_mode=mode, math_output="latex"))
    validator = jsonschema.Draft202012Validator(rust_office.schema())
    for event in result:
        validator.validate(event)
    if mode == "cached_value":
        assert result == legacy
        assert "office_math" not in str(result) and "math_ids" not in str(result)
        return
    original = cells(legacy)[addr]
    record = cells(result)[addr]
    assert {k: v for k, v in record.items() if k != "math_ids"} == original
    item = next(i for i in units(result)[0]["metadata"]["office_math"] if i["anchor"]["address"] == addr)
    assert record["math_ids"] == [item["id"]]
    assert item["source_ref"] == record["source_ref"]
    assert item["source_format"] == source.suffix[1:] + "_formula"
    assert item["original"] == record["formula"]
    assert item["latex"] == latex and item["mathml"] is None
    assert item["effective_mode"] == item["requested_mode"] == "faithful"


def test_shared_master_and_filtering():
    data = shared()
    baseline = events(data, "xlsx", math_output="latex")
    first, second = units(baseline)[0]["metadata"]["office_math"]
    assert first["original"] == 'B1+$C$1+LEN("D1")'
    assert second["original"] == 'B2+$C$1+LEN("D1")'
    assert second["latex"] == r'\mathrm{B2}+\mathrm{\$C\$1}+\operatorname{LEN}(\text{"D1"})'
    for config in (dict(sparse=True, batch_rows=1), dict(cell_range="A2", sparse=True)):
        result = events(data, "xlsx", math_output="latex", **config)
        items = units(result)[0]["metadata"]["office_math"]
        assert items[-1]["id"] == second["id"]
        assert items[-1]["source_ref"] == second["source_ref"]
        if "cell_range" in config:
            assert len(items) == 1 and set(cells(result)) == {"A2"}
    assert events(data, "xlsx", math_output="latex", formula_mode="cached_value") == events(
        data, "xlsx", formula_mode="cached_value")


@pytest.mark.parametrize(("formula", "expected"), CASES)
def test_faithful(formula, expected):
    result = events(formulas(formula), "xlsx", math_output="latex")
    item, = units(result)[0]["metadata"]["office_math"]
    assert item["status"] == "converted"
    assert item["original"] == formula
    assert item["latex"] == expected
    assert cells(result)["A1"]["raw_value"] == 42


def test_failure_isolation_and_budget():
    data = formulas('SUM("unclosed)', '1+2', 'A1+')
    result = events(data, "xlsx", math_output="latex")
    one, two, three = units(result)[0]["metadata"]["office_math"]
    assert one["status"] == three["status"] == "invalid"
    assert one["latex"] is None and two["latex"] == "1+2"
    for limits in [{"max_math_items": 2}, {"max_math_depth": 1}, {"max_math_nodes": 2}]:
        with pytest.raises(rust_office.OfficeError, match="PARSE_LIMIT_EXCEEDED"):
            rust_office.open(data, source_name="budget.xlsx", math_output="latex", limits=limits)


def test_excel_cli_parity():
    exe = os.environ.get("OFFICE_CLI", ROOT / "target/debug" / ("office-cli.exe" if os.name == "nt" else "office-cli"))
    for name in ("xls-formula.xls", "xlsx-unicode-formula.xlsx"):
        source = FIX / name
        output = subprocess.check_output([str(exe), "parse", str(source), "--math-output", "latex"])
        assert [json.loads(line) for line in output.splitlines()] == list(rust_office.open(source, math_output="latex"))

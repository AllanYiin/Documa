"""A09-A11: evidence must be present in the selected snapshot, not inferred."""
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

import pytest
from test_features import cells, events, units, xlsx


def sheet(formula, a2="<v>4</v>", *, row_attrs="", b1=2):
    return xlsx(
        f'<row r="1"><c r="A1"><v>0</v></c><c r="B1"><v>{b1}</v></c></row>'
        f'<row r="2" {row_attrs}><c r="A2">{a2}</c></row>'
        f'<row r="3"><c r="C3"><f>{escape(formula)}</f><v>7</v></c></row>'
    )


def parse(data, mode="mathematical", **opts):
    payload = events(data, "xlsx", math_output="both", math_mode=mode, **opts)
    items = units(payload)[0]["metadata"]["office_math"]
    return payload, next(i for i in items if i["anchor"]["address"] == "C3")


@pytest.mark.parametrize(("formula", "latex", "tag"), [
    ("SUM(A1:A2)", r"\sum_{i=1}^{2} A_{i}", "munderover"),
    ("AVERAGE(A1:A2)", r"\frac{\sum_{i=1}^{2} A_{i}}{2}", "mfrac"),
    ("PI()", r"\pi", "mi"),
    ("A1/B1", r"\frac{A_{1}}{B_{1}}", "mfrac"),
    ("SQRT(A1^2+B1^2)", r"\sqrt{A_{1}^{2}+B_{1}^{2}}", "msqrt"),
    ("IF(A1>0,A1,0)", r"\begin{cases}A_{1}&A_{1}>0\\0&\text{otherwise}\end{cases}", "mtable"),
])
def test_verified_rewrite(formula, latex, tag):
    data = sheet(formula)
    baseline, old = parse(data, "faithful")
    payload, item = parse(data, batch_rows=1, sparse=True)
    assert item["original"] == old["original"] == formula
    assert item["id"] == old["id"]
    assert item["status"] == "converted"
    assert item["effective_mode"] == item["requested_mode"] == "mathematical"
    assert item["latex"] == latex
    assert ET.fromstring(item["mathml"]).find(".//{*}"+tag) is not None
    assert cells(payload)["C3"] == cells(baseline)["C3"]


@pytest.mark.parametrize("data", [
    sheet("AVERAGE(A1:A2)", ""),
    sheet("AVERAGE(A1:A2)", "<f>1+1</f><v>2</v>"),
    sheet("SUM(A1:A2)", row_attrs='hidden="1"'),
    sheet("SUM(A1:A1048576)"),
    sheet("SUM($A$1:$A$2)"),
    sheet("A1/B1", b1=0),
    sheet("SQRT(A1^2+D1^2)"),
    sheet("IF(A1>0,B1,0)"),
    sheet("PI(1)"),
    sheet("A1/B1+PI()"),
    xlsx('<row r="1"><c r="A1"><v>0</v></c></row><row r="2"><c r="A2"/></row>'
         '<row r="3"><c r="A3" t="str"><v>缺考</v></c><c r="C3"><f>AVERAGE(A1:A4)</f><v>2</v></c></row>'
         '<row r="4"><c r="A4"><v>4</v></c></row>'),
    *[xlsx(f'<row r="1"><c r="A1" t="{t}"><v>{v}</v></c></row>'
           '<row r="3"><c r="C3"><f>SUM(A1:A1)</f></c></row>')
      for t,v in [("b","1"),("d","2024-04-01"),("e","#VALUE!"),("str","0")]],
], ids=lambda _: "unproven")
def test_requires_evidence(data):
    _, old = parse(data, "faithful", include_hidden=True)
    result, item = parse(data, include_hidden=True)
    assert item["requested_mode"] == "mathematical"
    assert item["effective_mode"] == "faithful"
    assert item["status"] == "fallback" and item["codes"] == ["MATH_UNPROVEN"]
    assert any(w["code"] == "MATH_UNPROVEN" for w in result[0]["warnings"])
    assert (item["latex"], item["mathml"]) == (old["latex"], old["mathml"])


def test_range_and_cached_only():
    data = sheet("AVERAGE(A1:A2)")
    _, item = parse(data, cell_range="C3")
    assert item["status"] == "fallback"
    assert events(data, "xlsx", formula_mode="cached_value", math_output="both",
                  math_mode="mathematical") == events(data, "xlsx", formula_mode="cached_value")


@pytest.mark.parametrize("formula", [
    "STDEV.S(A1:A2)", "NPV(0.1,A1:A2)", "XLOOKUP(A1,A1:A2,B1:B2)",
    "SUMIFS(B1:B2,A1:A2,1)", "FILTER(A1:A2,A1:A2>0)", "SUM(Table1[[#Data],[Net]])",
    "SUM((A1:B2,C1:D2))", "SUM(A1:B3 B2:C3)", "{1,2;3,4}", "@A1", "B2#",
    "'[Rates.xlsx]Q 1'!$B$1", "[1]Sheet1!A1", "SUM([@Price],Table1[Qty])",
])
def test_advanced_grammar(formula):
    _, item = parse(sheet(formula), "faithful")
    assert item["status"] == "converted" and item["original"] == formula
    assert item["latex"]
    ET.fromstring(item["mathml"])


def test_no_external_copy_when_ignored():
    data = sheet("'[Rates.xlsx]Q 1'!$B$1")
    assert events(data, "xlsx", math_output="both", external_links="ignore") == events(
        data, "xlsx", external_links="ignore")

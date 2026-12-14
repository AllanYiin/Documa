"""P1 A08/A11: structural assertions against independently specified MathML and LaTeX."""
from pathlib import Path
from xml.etree import ElementTree as ET
import jsonschema
import pytest
import rust_office
from math_samples import word, slides, FRACTION, math_size
from test_math_word import run, arg
from test_math_excel import formulas, CASES

NS = "{http://www.w3.org/1998/Math/MathML}"
MATRIX = ("<m:m><m:mr>"+arg("e","a")+arg("e","b")+"</m:mr>"
          "<m:mr>"+arg("e","c")+arg("e","d")+"</m:mr></m:m>")
ARRAY = "<m:eqArr>"+arg("e","x=1")+arg("e","y=2")+"</m:eqArr>"


def results(data, name="test.docx", **opts):
    payload = list(rust_office.open(data, source_name=name, math_output="both", **opts))
    validator = jsonschema.Draft202012Validator(rust_office.schema())
    for event in payload:
        validator.validate(event)
    return payload[1]["unit"]["metadata"]["office_math"]


def equation(xml):
    return word("<w:p><m:oMathPara><m:oMath>"+xml+"</m:oMath></m:oMathPara></w:p>")


def check_mathml(item, display="block"):
    root = ET.fromstring(item["mathml"])
    assert root.tag == NS+"math" and root.attrib == {"display": display}
    allowed = set("math mrow mo mn mi mtext mfrac msqrt mroot msub msup msubsup munder mover munderover mtable mtr mtd".split())
    assert all(el.tag.startswith(NS) and el.tag[len(NS):] in allowed for el in root.iter())
    assert not any(el.attrib for el in list(root.iter())[1:])
    return root


@pytest.mark.parametrize(("source","tex","tag"),[
    (MATRIX,r"\begin{matrix}a&b\\c&d\end{matrix}","mtable"),
    (ARRAY,r"\begin{aligned}x=1\\y=2\end{aligned}","mtable"),
    ('<m:d><m:dPr><m:begChr m:val="{"/><m:endChr m:val=""/></m:dPr><m:e>'+MATRIX+'</m:e></m:d>',
     r"\left\{\begin{matrix}a&b\\c&d\end{matrix}\right.","mtable"),
    ('<m:limLow>'+arg("e","lim")+arg("lim","x→0")+'</m:limLow>',r"\lim_{x\to 0}","munder"),
    ('<m:acc><m:accPr><m:chr m:val="→"/></m:accPr>'+arg("e","v")+'</m:acc>',r"\vec{v}","mover"),
    ('<m:bar>'+arg("e","x")+'</m:bar>',r"\bar{x}","mover"),
    ('<m:nary><m:naryPr><m:chr m:val="∬"/></m:naryPr>'+arg("sub","D")+arg("e","f")+'</m:nary>',
     r"\iint_{D} f","munder"),
    ('<m:nary><m:naryPr><m:chr m:val="∭"/></m:naryPr>'+arg("sub","a")+arg("sup","b")+arg("e","f")+'</m:nary>',
     r"\iiint_{a}^{b} f","munderover"),
    ("<m:rad>"+arg("deg","3")+arg("e","x")+"</m:rad>",r"\sqrt[3]{x}","mroot"),
    ("<m:sSubSup>"+arg("e","x")+arg("sub","i")+arg("sup","2")+"</m:sSubSup>",r"x_{i}^{2}","msubsup"),
])
def test_complex_equations(source, tex, tag):
    data = equation(source)
    item, = results(data)
    assert item["latex"] == tex
    root = check_mathml(item)
    assert root.find(".//"+NS+tag) is not None
    if MATRIX in source:
        assert [["".join(c.itertext()) for c in row] for row in root.iter(NS+"mtr")] == [["a","b"],["c","d"]]
    if tag == "mroot":
        assert ["".join(c.itertext()) for c in root.find(".//"+NS+"mroot")] == ["x","3"]
    if tag == "munderover":
        assert ["".join(c.itertext()) for c in root.find(".//"+NS+tag)] == ["∭","a","b"]
    previous = list(rust_office.open(data, source_name="test.docx", math_output="latex"))
    assert dict(item, mathml=None) == previous[1]["unit"]["metadata"]["office_math"][0]


def test_formats_preserve_literals_and_limits():
    data = equation(run("&lt;open&gt;&amp;\\alpha"))
    item, = results(data)
    root = check_mathml(item)
    assert "".join(root.itertext()) == "<open>&\\alpha"
    assert r"\alpha" not in item["latex"]
    size = math_size(list(rust_office.open(data, source_name="test.docx", math_output="both")))
    assert results(data,limits={"max_math_bytes":size}) == [item]
    with pytest.raises(rust_office.OfficeError,match="PARSE_LIMIT_EXCEEDED"):
        results(data,limits={"max_math_bytes":size-1})
    bad, = results(equation("<m:m><m:mr/></m:m>"))
    assert bad["status"] == "invalid" and bad["latex"] is None and bad["mathml"] is None


def test_dual_output_on_all_hosts():
    for source,name in [(slides(),"test.pptx"),(word("<w:p>"+FRACTION+"</w:p>"),"test.docx")]:
        item, = results(source,name)
        frac = check_mathml(item,"inline").find(".//"+NS+"mfrac")
        assert ["".join(c.itertext()) for c in frac] == ["x","y"]
    items = results(formulas(*(row[0] for row in CASES)),"test.xlsx")
    assert [i["latex"] for i in items] == [row[1] for row in CASES]
    for item in items:
        check_mathml(item,"inline")
    legacy = Path(__file__).resolve().parents[1] / "fixtures/xls-formula.xls"
    xls = results(legacy.read_bytes(),legacy.name)
    assert "⋅" in "".join(check_mathml(xls[0],"inline").itertext())

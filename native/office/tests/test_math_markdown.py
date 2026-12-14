"""A12/A18: math-aware export, safe file replacement and batch parity."""
import os
from pathlib import Path
import subprocess
import json

import pytest
from math_samples import FRACTION, word, shared, slides


ROOT = Path(__file__).resolve().parents[1]
CLI = str(os.environ.get("OFFICE_CLI", ROOT / "target/debug" /
                         ("office-cli.exe" if os.name == "nt" else "office-cli")))


def render(path, data, *extra):
    path.write_bytes(data)
    args = [CLI, "parse", str(path), "--math-output", "both", "--format", "markdown", *extra]
    return subprocess.check_output(args).decode("utf-8").replace("\r\n", "\n")


def test_inline_and_display(tmp_path):
    data = word("<w:p><w:r><w:t>報價 $5 😀</w:t></w:r>"+FRACTION+
                "<w:r><w:t> 和 </w:t></w:r>"+FRACTION+"</w:p>"
                "<w:p><m:oMathPara>"+FRACTION+"</m:oMathPara></w:p>")
    md = render(tmp_path/"test.docx", data)
    assert r"報價 \$5 😀$\frac{x}{y}$ 和 $\frac{x}{y}$" in md
    assert "\n$$\n\\frac{x}{y}\n$$\n" in md
    assert md.count(r"\frac{x}{y}") == 3
    assert "xy" not in md and "<math" not in md
    assert r"ratio=$\frac{x}{y}$" in render(tmp_path/"deck.pptx",slides())


def test_table_fences_and_unknown(tmp_path):
    fence = ('<m:oMath><m:d><m:dPr><m:begChr m:val="|"/><m:endChr m:val="|"/>'
             '</m:dPr><m:e><m:r><m:t>x</m:t></m:r></m:e></m:d></m:oMath>')
    data = word("<w:tbl><w:tr><w:tc><w:p>"+fence+"</w:p></w:tc><w:tc><w:p>"+FRACTION+
                "</w:p></w:tc></w:tr></w:tbl>"
                "<w:p><m:oMath><m:future><m:r><m:t>原式</m:t></m:r></m:future></m:oMath></w:p>")
    md = render(tmp_path/"table.docx",data)
    assert r"| [1] | $\frac{x}{y}$ |" in md and md.count(r"\left|x\right|")==1
    assert "R1C1" in md and "MATH_UNSUPPORTED" in md and md.count("原式")==1


@pytest.mark.parametrize("args",[[],["--sparse","--batch-rows","1"]])
def test_xlsx_appended_references(tmp_path,args):
    md = render(tmp_path/"shared.xlsx",shared(),"--math-mode","mathematical",*args)
    assert md.count("MATH_UNPROVEN")==2
    for i in (1,2):
        assert md.count(f"xlsx:sheet:Data:cell:A{i}")==1
        assert md.count(r"\mathrm{B"+str(i)+"}")==1
    assert "<math" not in md


def test_atomic_aliases_and_batch(tmp_path):
    src = tmp_path/"inputs"
    src.mkdir()
    doc = src/"math.docx"
    original = word("<w:p>"+FRACTION+"</w:p>")
    expected = render(doc, original)
    alias = tmp_path/"alias.md"
    os.link(doc, alias)
    cmd=[CLI,"parse",str(doc),"--math-output","latex","--format","markdown"]
    for path in (doc,alias):
        result=subprocess.run([*cmd,"--output",str(path)],capture_output=True)
        assert result.returncode and json.loads(result.stderr)["code"]=="OFFICE_OUTPUT_CONFLICT"
        assert doc.read_bytes()==original
    target = tmp_path/"previous.md"
    target.write_bytes(b"old")
    failure=subprocess.run([*cmd,"--output",str(target),"--options-json",
                            '{"limits":{"max_math_bytes":1}}'],capture_output=True)
    assert failure.returncode and target.read_bytes()==b"old"
    subprocess.run([*cmd,"--output",str(target)],check=True)
    assert target.read_text(encoding="utf-8")==expected
    assert not list(tmp_path.glob(".office-*"))
    folder=tmp_path/"batch"
    subprocess.run([CLI,"batch",str(src),"--output-dir",str(folder),"--format","markdown",
                    "--math-output","latex"],check=True)
    assert (folder/"math.docx.md").read_text(encoding="utf-8")==expected
    assert doc.read_bytes()==original

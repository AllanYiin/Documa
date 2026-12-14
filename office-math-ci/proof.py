"""CI-only evidence for the standalone Office parser. Use only public MIT fixtures."""
from pathlib import Path
from xml.etree import ElementTree
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def load(path):
    return json.loads(Path(path).read_bytes())

for name, expected in load("sources.json").items():
    assert digest(Path(name)) == expected, name
print("SOURCE_MANIFEST", digest(Path("sources.json")))

if sys.argv[1] == "prepare":
    assets = Path(sys.argv[2])
    for fixture in load("fixtures/manifest.json")["fixtures"]:
        assert fixture["license"] == "MIT"
        name = fixture["path"]
        assert Path(name).name == name
        assert digest(assets / name) == fixture["sha256"], name
        shutil.copyfile(assets / name, Path("fixtures") / name)
    # Same comparison tests, separate redistributable data. No private files.
    public = Path("fixtures/real-world")
    public.mkdir()
    shutil.copyfile("LICENSE", public / "LICENSE")
    cases = []
    for entry in load("public-comparisons.json"):
        case = entry["case"]
        assert case["license"] == "MIT" and case["scope"] == "redistribution"
        shutil.copyfile(Path("fixtures") / case["path"], public / case["path"])
        save(public / case["golden"], entry["expected"])
        cases.append(case)
    assert {c["format"] for c in cases} == {"docx", "xlsx", "xls", "pptx"}
    save(public / "manifest.json", {"schema_version": 1, "fixtures": cases,
         "purpose": "Public synthetic compatibility cases only. No private release corpus."})
    Path("reports").mkdir()
elif sys.argv[1] == "identify":
    import rust_office
    cli = Path(os.environ["OFFICE_CLI"]).resolve()
    wheel, = Path("dist").glob("*.whl")
    version, contract = rust_office.version_info()
    def run(*cmd):
        return subprocess.check_output(cmd, text=True).strip()
    data = dict(commit=os.environ["GITHUB_SHA"], platform=sys.platform, os=platform.mac_ver()[0],
                arch=platform.machine(), python=platform.python_version(), rust=run("rustc", "--version"),
                version=version, contract=contract, cli=str(cli), cli_sha256=digest(cli),
                cli_version=run(cli, "--version"), module=rust_office.__file__,
                wheel=wheel.name, wheel_sha256=digest(wheel), sources_sha256=digest(Path("sources.json")),
                corpus="public synthetic comparisons only")
    assert sys.platform == "darwin" and data["os"]
    assert data["python"].startswith(os.environ["EXPECTED_PYTHON"] + ".")
    assert (version, contract) == ("0.2.0", "office-layout-v1")
    assert data["cli_version"] == "rust-office " + version
    assert cli == Path("target/debug/office-cli").resolve()
    assert Path(rust_office.__file__).resolve().is_relative_to(Path(".wheel-smoke").resolve())
    assert json.loads(run(cli, "capabilities")) == rust_office.capabilities()
    save("reports/identity.json", data)
    print("IDENTITY", json.dumps(data, sort_keys=True))
elif sys.argv[1] == "audit":
    path = Path("reports/pytest.xml")
    root = ElementTree.parse(path)
    cases = root.findall(".//testcase")
    assert len(cases) == 291, len(cases)
    assert not [c for c in cases if any(c.find(k) is not None for k in ("skipped","error","failure"))]
    assert sum("test_real_world_golden_and_independent_reader" in c.attrib["name"] for c in cases) == 4
    info = load("reports/identity.json")
    info.update(tests=len(cases), junit_sha256=digest(path))
    save("reports/identity.json", info)
    print("VERIFIED", json.dumps(info, sort_keys=True))
else:
    raise SystemExit("unknown verification command")

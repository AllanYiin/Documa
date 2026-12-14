"""Compare isolated release wheels on the fixed Office Math workloads (A20)."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LIMITS = {"off": 1.10, "latex": 3.0, "both": 5.0}


def inputs(directory):
    sys.path.insert(0, str(ROOT / "tests"))
    from math_samples import FRACTION, SHEET, package, shared, word
    from io import BytesIO

    equation = directory / "fractions.docx"
    equation.write_bytes(word(("<w:p>" + FRACTION + "</w:p>") * 1000))
    workbook = directory / "formulas.xlsx"
    with zipfile.ZipFile(BytesIO(shared())) as z:
        parts = {key: z.read(key).decode("utf-8") for key in z.namelist()}
    rows = "".join(f'<row r="{i}"><c r="A{i}"><f>B{i}*2</f><v>{2*i}</v></c></row>'
                   for i in range(1, 10001))
    parts["xl/worksheets/sheet1.xml"] = f'<worksheet xmlns="{SHEET}"><sheetData>{rows}</sheetData></worksheet>'
    workbook.write_bytes(package(parts))
    return (equation, workbook)


def worker(path, mode):
    import psutil
    import rust_office

    if ("office_math" in rust_office.capabilities()) != (mode != "baseline"):
        raise RuntimeError(f"Incorrect {mode} wheel at {rust_office.__file__}")
    options = {} if mode == "baseline" else {"math_output": mode}
    start = time.perf_counter()
    objects = formulas = 0
    terminal = False
    for event in rust_office.open(path, **options):
        if event["event"] == "unit":
            unit = event["unit"]
            for block in unit["blocks"]:
                objects += len(block["metadata"]["cell_records"]) if path.suffix == ".xlsx" else 1
            formulas += len(unit["metadata"].get("office_math", []))
        terminal = event["event"] == "document_end" and event["status"] == "ok"
    elapsed = time.perf_counter() - start
    if os.name == "nt":
        peak = psutil.Process().memory_info().peak_wset
    else:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != "darwin":
            peak *= 1024
    count = 10000 if path.suffix == ".xlsx" else 1000
    if not terminal or objects != count or formulas != (count if mode in ("latex", "both") else 0):
        raise RuntimeError((terminal, objects, formulas))
    print(json.dumps(dict(seconds=elapsed, peak_rss_bytes=peak, objects=objects, formulas=formulas,
                          version=rust_office.version_info(), module=rust_office.__file__)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, default=ROOT / "tmp/math-loop/baseline-wheel",
                        help="Isolated installation of the pre-math release wheel")
    parser.add_argument("--out", type=Path, default=ROOT / "reports/benchmark-math.json")
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--mode", choices=["baseline", *LIMITS])
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.mode)
        return 0
    if not (args.baseline / "rust_office").is_dir():
        parser.error("Install the old release wheel with pip --target DIR and specify --baseline DIR.")
    report = {"platform": platform.platform(), "python": platform.python_version(), "limits": LIMITS,
              "warmups": 1, "runs": 5, "workloads": {}, "status": "PASS"}
    with tempfile.TemporaryDirectory() as tmp:
        for source in inputs(Path(tmp)):
            groups = {key: [] for key in ["baseline", *LIMITS]}
            for i in range(6):
                for mode, group in groups.items():
                    env = os.environ.copy()
                    if mode == "baseline":
                        env["PYTHONPATH"] = str(args.baseline.resolve())
                    result = subprocess.check_output(
                        [sys.executable, "-B", __file__, "--worker", str(source), "--mode", mode],
                        encoding="utf-8", env=env,
                    )
                    if i:
                        group.append(json.loads(result))
            metrics = ("seconds", "peak_rss_bytes")
            medians = {k:{metric:statistics.median(r[metric] for r in g) for metric in metrics}
                       for k,g in groups.items()}
            ratios = {}
            for mode, limit in LIMITS.items():
                relative = medians["baseline" if mode == "off" else "off"]
                ratios[mode] = {key:medians[mode][key]/relative[key] for key in metrics}
                if max(ratios[mode].values()) > limit:
                    report["status"] = "FAIL"
            report["workloads"][source.name] = dict(sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                                                     samples=groups, medians=medians, ratios=ratios)
            print(source.name, ratios, flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["status"])
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())

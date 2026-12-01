"""Measure executable changed lines and the agreed core branch coverage."""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
from pathlib import Path
from xml.etree import ElementTree


CORE_FILES = (
    "src/documa/core/ir.py",
    "src/documa/core/errors.py",
    "src/documa/interfaces/tool_schemas.py",
    "src/documa/interfaces/tool_profiles.py",
    "src/documa/codegraph/paths.py",
    "src/documa/codegraph/query_store.py",
    "src/documa/codegraph/repository.py",
    "src/documa/codegraph/schema/migrations.py",
    "src/documa/codegraph/scope.py",
    "src/documa/codegraph/sync_state.py",
)
LINE_MINIMUM = 85
BRANCH_MINIMUM = 90
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
BRANCHES = re.compile(r"\d+% \((\d+)/(\d+)\)")


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], encoding="utf-8").strip("\n")


def changed_lines(diff: str) -> dict[str, set[int]]:
    changed: dict[str, set[int]] = {}
    path = None
    in_header = False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path = None
            in_header = True
        elif in_header and line.startswith("+++ "):
            target = line[4:]
            if target.startswith('"'):
                target = ast.literal_eval(target)
            target = target.removesuffix("\t")
            if target.startswith("b/src/documa/") and target.endswith(".py"):
                path = target[2:]
        elif match := HUNK.match(line):
            in_header = False
            start = int(match[1])
            count = int(match[2]) if match[2] is not None else 1
            if path and count:
                changed.setdefault(path, set()).update(range(start, start + count))
    return changed


def metric(covered: int, total: int, minimum: int) -> dict[str, int | float | str | None]:
    return {
        "covered": covered,
        "total": total,
        "percent": round(100 * covered / total, 2) if total else None,
        "minimum": minimum,
        "status": "not_applicable" if not total else "pass" if 100 * covered >= minimum * total else "below_threshold",
    }


def measure(report: Path, changed: dict[str, set[int]]) -> dict:
    coverage = ElementTree.parse(report).getroot()
    if coverage.tag != "coverage" or int(coverage.get("branches-valid", "0")) <= 0:
        raise ValueError("A coverage XML report with branch data is required")
    files: dict[str, list[ElementTree.Element]] = {}
    for item in coverage.findall(".//class"):
        path = item.attrib["filename"].replace("\\", "/")
        files.setdefault(path, []).extend(item.findall("./lines/line"))
    missing = (changed.keys() | set(CORE_FILES)) - files.keys()
    if missing:
        raise ValueError(f"Coverage is missing source files: {', '.join(sorted(missing))}")

    changed_hits = changed_total = 0
    missed: dict[str, list[int]] = {}
    for path, positions in sorted(changed.items()):
        for line in files[path]:
            number = int(line.attrib["number"])
            if number in positions:
                changed_total += 1
                if int(line.attrib["hits"]) > 0:
                    changed_hits += 1
                else:
                    missed.setdefault(path, []).append(number)

    core_hits = core_total = 0
    per_file = {}
    for path in CORE_FILES:
        file_hits = file_total = 0
        for line in files[path]:
            if line.get("branch") == "true":
                match = BRANCHES.fullmatch(line.get("condition-coverage", ""))
                if not match or not 0 <= int(match[1]) <= int(match[2]):
                    raise ValueError(f"Invalid branch counts for {path}:{line.get('number')}")
                file_hits += int(match[1])
                file_total += int(match[2])
        per_file[path] = {"covered": file_hits, "total": file_total}
        core_hits += file_hits
        core_total += file_total
    if not core_total:
        raise ValueError("Core coverage did not include any branch measurements")
    return {
        "changed_lines": metric(changed_hits, changed_total, LINE_MINIMUM),
        "core_branches": metric(core_hits, core_total, BRANCH_MINIMUM),
        "missing_changed_lines": missed,
        "core_files": per_file,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--coverage", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--enforce", action="store_true")
    args = parser.parse_args()
    try:
        base = git("rev-parse", "--verify", "--end-of-options", f"{args.base}^{{commit}}")
        merge_base = git("merge-base", base, "HEAD")
        diff = git(
            "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv",
            "--src-prefix=a/", "--dst-prefix=b/", "--find-renames", "--unified=0", merge_base,
            "--", "src/documa/",
        )
        changes = changed_lines(diff)
        untracked = git("ls-files", "--others", "--exclude-standard", "-z", "--", "src/documa/")
        for filename in untracked.split("\0"):
            if filename.endswith(".py"):
                lines = Path(filename).read_bytes().splitlines()
                changes[filename] = set(range(1, len(lines) + 1))
        data = measure(args.coverage, changes)
        passed = all(data[key]["status"] != "below_threshold" for key in ("changed_lines", "core_branches"))
        data.update(
            sha=git("rev-parse", "HEAD"), merge_base=merge_base,
            tracked_worktree_dirty=bool(git("status", "--porcelain=v1", "--untracked-files=no")),
            mode="required" if args.enforce else "observe", status="pass" if passed else "below_threshold",
        )
    except (OSError, SyntaxError, KeyError, ValueError, subprocess.CalledProcessError, ElementTree.ParseError) as exc:
        data = {"status": "invalid", "error": str(exc)}
        args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"Coverage evidence unavailable: {exc}")
        return 2

    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"\nCoverage policy ({data['mode']}) on `{data['sha'][:12]}`")
    for name in ("changed_lines", "core_branches"):
        result = data[name]
        value = "n/a" if result["percent"] is None else f"{result['percent']:.2f}%"
        print(f"- {name}: {value} ({result['covered']}/{result['total']}, target {result['minimum']}%)")
    return int(args.enforce and not passed)


if __name__ == "__main__":
    raise SystemExit(main())

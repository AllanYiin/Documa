"""Verify the checked-out commit's installed wheel and sdist artifact receipts."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import quote

try:
    from .package_release import installed_evidence, sha256
    from .verify_release_artifacts import REQUIRED_WHEEL_TAGS, release_version, require_assertions, verify
except ImportError:  # Direct script execution.
    from package_release import installed_evidence, sha256
    from verify_release_artifacts import REQUIRED_WHEEL_TAGS, release_version, require_assertions, verify


def artifact_receipt(path: Path, commit: str) -> dict:
    require_assertions()
    directory = path.parent
    observed_sha = (directory / "commit.txt").read_text(encoding="utf-8-sig").strip()
    assert observed_sha == commit, f"Candidate SHA mismatch for {path.name}: {observed_sha}"
    digest = sha256(path)
    expected = (directory / "SHA256SUMS.txt").read_text(encoding="utf-8-sig").strip().split(maxsplit=1)
    # GNU sha256sum prefixes binary-mode filenames with an asterisk.
    assert expected in ([digest, path.name], [digest, "*" + path.name]), (
        f"Candidate artifact digest mismatch for {path.name}"
    )
    check = (directory / "pip-check.txt").read_text(encoding="utf-8-sig")
    assert "No broken requirements found" in check, f"pip check evidence missing for {path.name}"
    doctor = json.loads((directory / "doctor.json").read_text(encoding="utf-8-sig"))
    assert doctor["status"] == "ok" and doctor["summary"]["failed"] == 0, f"Doctor check failed for {path.name}"
    smoke = json.loads((directory / "smoke.json").read_text(encoding="utf-8-sig"))
    assert smoke["status"] == "PASS" and smoke["search_read_cite"] == "PASS", f"Smoke failed for {path.name}"
    requirements = sorted((directory / "constraints.txt").read_text(encoding="utf-8-sig").splitlines())
    assert requirements and all(re.fullmatch(r"[\w.-]+==[\w.+!-]+", pin) for pin in requirements), (
        f"Exact installed dependency constraints missing for {path.name}"
    )
    return {"artifact": path.name, "sha256": digest, "commit": commit, "installed": smoke, "constraints": requirements}


def make_sbom(receipt: dict) -> dict:
    components = []
    for pin in receipt["constraints"]:
        name, version = pin.split("==", 1)
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        components.append({"type": "library", "name": name, "version": version, "purl": f"pkg:pypi/{normalized}@{quote(version, safe='')}"})
    for module, digest in sorted(receipt["installed"]["native_sha256"].items()):
        components.append({"type": "library", "name": module, "hashes": [{"alg": "SHA-256", "content": digest}]})
    return {
        "$schema": "https://cyclonedx.org/schema/bom-1.7.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.7",
        "version": 1,
        "metadata": {
            "component": {
                "type": "library", "name": receipt["artifact"], "version": receipt["installed"]["documa"],
                "hashes": [{"alg": "SHA-256", "content": receipt["sha256"]}],
            },
            "properties": [{"name": "documa:source-commit", "value": receipt["commit"]}],
        },
        "components": components,
    }


def verify_candidate(artifacts: Path, commit: str) -> dict:
    require_assertions()
    prefix = f"documa-{release_version()}-"
    wheels = sorted(artifacts.rglob("*.whl"))
    tags = {wheel.name.removeprefix(prefix).removesuffix(".whl") for wheel in wheels}
    assert len(wheels) == len(REQUIRED_WHEEL_TAGS) and tags == REQUIRED_WHEEL_TAGS, (
        f"Incomplete wheel matrix: missing {REQUIRED_WHEEL_TAGS - tags}; unexpected {tags - REQUIRED_WHEEL_TAGS}"
    )
    sdist, = artifacts.rglob(f"documa-{release_version()}.tar.gz")
    source = artifact_receipt(sdist, commit)
    assert source["installed"]["documa"] == release_version(), "Source archive installed the wrong version"

    verified = []
    for wheel in wheels:
        receipt = artifact_receipt(wheel, commit)
        installed = receipt["installed"]
        abi, _, platform = wheel.name.removeprefix(prefix).removesuffix(".whl").split("-", 2)
        expected_python = f"{abi[2]}.{abi[3:]}."
        assert installed["python"].startswith(expected_python), f"Wrong Python ABI in smoke for {wheel.name}"
        machine = installed["machine"].lower()
        expected_machine = {"aarch64", "arm64"} if platform.endswith(("aarch64", "arm64")) else {"x86_64", "amd64"}
        assert machine in expected_machine, f"Wrong architecture in smoke for {wheel.name}"
        installed_evidence(wheel, installed)
        verified.append({**receipt, "archive_checks": verify(wheel, sdist)["checks"]})
    return {"status": "PASS", "scope": "built_artifacts", "commit": commit, "sdist": source, "wheels": verified}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    assert args.commit == head, "The checkout must match the candidate commit"
    report = verify_candidate(args.artifacts, head)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    directory = args.output.with_name("candidate-sbom")
    directory.mkdir(exist_ok=True)
    for receipt in [*report["wheels"], report["sdist"]]:
        (directory / f"{receipt['artifact']}.cdx.json").write_text(
            json.dumps(make_sbom(receipt), ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )

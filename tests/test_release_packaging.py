import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from scripts import verify_release_candidate as candidate_verification
from scripts.package_release import bundle_zip, installed_evidence
from scripts.verify_release_artifacts import REQUIRED_WHEEL_TAGS, verify_windows_binary
from scripts.verify_release_candidate import artifact_receipt, make_sbom, verify_candidate


def test_installed_evidence_rejects_an_old_native_build(tmp_path):
    wheel = tmp_path / "documa-0.9.0-cp310-cp310-manylinux_2_28_aarch64.whl"
    modules = ["rust_pdf._native", "rust_office._core", "documa._vendor.lingxi._core"]
    with zipfile.ZipFile(wheel, "w") as archive:
        for module in modules:
            archive.writestr(module.replace(".", "/") + ".so", b"new-native")
    smoke = {"status": "PASS", "documa": "0.9.0", "lingxi": "0.4.5", "external_lingxi": False, "rust_pdf_spacing": "PASS",
             "native_sha256": {m: hashlib.sha256(b"new-native").hexdigest() for m in modules}}
    installed_evidence(wheel, smoke)
    smoke["native_sha256"]["rust_pdf._native"] = hashlib.sha256(b"old-native").hexdigest()
    with pytest.raises(AssertionError):
        installed_evidence(wheel, smoke)


def test_bundle_has_only_selected_platform_and_verifiable_relative_paths(tmp_path):
    selected = tmp_path / "runtime/linux-arm64/runtime.whl"
    selected.parent.mkdir(parents=True)
    selected.write_bytes(b"arm-native")
    unrelated = tmp_path / "runtime/windows/runtime.whl"
    unrelated.parent.mkdir()
    unrelated.write_bytes(b"windows-native")
    one, two = tmp_path / "one.zip", tmp_path / "two.zip"
    bundle_zip(one, tmp_path, [selected])
    bundle_zip(two, tmp_path, [selected])
    assert one.read_bytes() == two.read_bytes()
    with zipfile.ZipFile(one) as archive:
        assert set(archive.namelist()) == {"runtime/linux-arm64/runtime.whl", "SHA256SUMS.txt"}
        digest, name = archive.read("SHA256SUMS.txt").decode().strip().split("  ")
        assert hashlib.sha256(archive.read(name)).hexdigest() == digest


def test_release_candidate_rejects_an_incomplete_platform_matrix(tmp_path):
    (tmp_path / "documa-0.9.0-cp310-cp310-win_amd64.whl").touch()
    with pytest.raises(AssertionError, match="Incomplete wheel matrix"):
        verify_candidate(tmp_path, "a" * 40)


@pytest.mark.parametrize(("platform", "machine"), [("win_arm64", 0xAA64), ("win_amd64", 0x8664)])
def test_windows_wheel_requires_the_matching_pe_machine(platform, machine):
    native = bytearray(70)
    native[:2] = b"MZ"
    native[60:64] = (64).to_bytes(4, "little")
    native[64:68] = b"PE\x00\x00"
    native[68:70] = machine.to_bytes(2, "little")
    data = bytes(native)
    verify_windows_binary(data, platform, "_native.pyd")
    other_platform = "win_amd64" if platform == "win_arm64" else "win_arm64"
    with pytest.raises(AssertionError, match="Wrong PE machine"):
        verify_windows_binary(data, other_platform, "_native.pyd")


def test_release_candidate_accepts_windows_arm64_smoke_and_rejects_x64(tmp_path, monkeypatch):
    for tag in REQUIRED_WHEEL_TAGS:
        (tmp_path / f"documa-0.9.0-{tag}.whl").touch()
    (tmp_path / "documa-0.9.0.tar.gz").touch()
    windows_arm_machine = "ARM64"

    def receipt(path, _commit):
        installed = {"documa": "0.9.0"}
        if path.suffix == ".whl":
            _, _, abi, _, platform = path.stem.split("-")
            machine = {"win_arm64": windows_arm_machine, "manylinux_2_28_aarch64": "aarch64"}.get(platform, "AMD64")
            installed.update(python=f"3.{abi[3:]}.0", machine=machine)
        return {"installed": installed}

    monkeypatch.setattr(candidate_verification, "artifact_receipt", receipt)
    monkeypatch.setattr(candidate_verification, "installed_evidence", lambda *_: None)
    monkeypatch.setattr(candidate_verification, "verify", lambda *_: {"checks": []})
    assert verify_candidate(tmp_path, "a" * 40)["status"] == "PASS"
    windows_arm_machine = "AMD64"
    with pytest.raises(AssertionError, match=r"Wrong architecture.*win_arm64"):
        verify_candidate(tmp_path, "a" * 40)


def test_release_candidate_rejects_smoke_from_the_wrong_python_abi(tmp_path, monkeypatch):
    for tag in REQUIRED_WHEEL_TAGS:
        (tmp_path / f"documa-0.9.0-{tag}.whl").touch()
    (tmp_path / "documa-0.9.0.tar.gz").touch()
    monkeypatch.setattr(candidate_verification, "artifact_receipt", lambda _, __: {
        "installed": {"documa": "0.9.0", "python": "3.13.0"},
    })
    with pytest.raises(AssertionError, match="Wrong Python ABI"):
        verify_candidate(tmp_path, "a" * 40)


@pytest.mark.parametrize("marker", [" ", "*"])
def test_candidate_receipt_checks_revision_digest_and_required_reports(tmp_path, marker):
    artifact = tmp_path / "documa-0.9.0-cp310-cp310-win_amd64.whl"
    artifact.write_bytes(b"candidate-wheel")
    revision = "a" * 40
    (tmp_path / "commit.txt").write_text(revision, encoding="utf-8")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    (tmp_path / "SHA256SUMS.txt").write_text(f"{digest} {marker}{artifact.name}\n", encoding="utf-8")
    (tmp_path / "pip-check.txt").write_text("No broken requirements found.\n", encoding="utf-8")
    (tmp_path / "doctor.json").write_text(json.dumps({"status": "ok", "summary": {"failed": 0}}), encoding="utf-8")
    (tmp_path / "constraints.txt").write_text("PyMuPDF==1.28.2\n", encoding="utf-8")
    with pytest.raises(AssertionError, match="SHA mismatch"):
        artifact_receipt(artifact, "b" * 40)
    with pytest.raises(OSError, match="smoke.json"):
        artifact_receipt(artifact, revision)
    (tmp_path / "smoke.json").write_text(json.dumps({
        "status": "PASS", "search_read_cite": "PASS", "documa": "0.9.0",
        "native_sha256": {"rust_pdf._native": digest},
    }), encoding="utf-8")
    receipt = artifact_receipt(artifact, revision)
    bom = make_sbom(receipt)
    assert bom["metadata"]["properties"] == [{"name": "documa:source-commit", "value": revision}]
    assert bom["components"][0]["purl"] == "pkg:pypi/pymupdf@1.28.2"
    assert bom["components"][1]["hashes"] == [{"alg": "SHA-256", "content": digest}]
    artifact.write_bytes(b"changed-after-testing")
    with pytest.raises(AssertionError, match="artifact digest mismatch"):
        artifact_receipt(artifact, revision)


@pytest.mark.parametrize("call", [
    "from scripts.verify_release_candidate import verify_candidate; verify_candidate(Path('.'), 'a' * 40)",
    "from scripts.verify_release_artifacts import verify; verify(Path('missing.whl'), Path('missing.tar.gz'))",
    "from scripts.package_release import installed_evidence; installed_evidence(Path('missing.whl'), {})",
])
def test_release_verification_rejects_disabled_assertions(call):
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-B", "-O", "-c", f"from pathlib import Path; {call}"],
        cwd=root, capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert "Release verification requires Python assertions to be enabled" in result.stderr

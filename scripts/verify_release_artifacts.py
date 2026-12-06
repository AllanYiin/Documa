"""Verify Documa release archives against source, native models and metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WHEEL_BUNDLE_PLATFORMS = {
    "manylinux_2_28_aarch64": "linux-arm64",
    "manylinux_2_28_x86_64": "linux-x86_64",
    "win_amd64": "windows-x86_64",
    "win_arm64": "windows-arm64",
}
WINDOWS_PE_MACHINES = {"win_amd64": 0x8664, "win_arm64": 0xAA64}
REQUIRED_WHEEL_TAGS = {"cp310-cp310-win_amd64"} | {
    f"{abi}-{abi}-win_arm64" for abi in ("cp310", "cp311", "cp312")
} | {
    f"{abi}-{abi}-manylinux_2_28_{arch}"
    for abi in ("cp310", "cp311", "cp312")
    for arch in ("x86_64", "aarch64")
}


def require_assertions() -> None:
    """Refuse to issue release evidence if Python has removed the checks."""
    if not __debug__:
        raise RuntimeError("Release verification requires Python assertions to be enabled")


def release_version() -> str:
    return re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]


def verify_windows_binary(data: bytes, platform: str, member: str) -> None:
    pe_offset = int.from_bytes(data[60:64], "little")
    assert data[:2] == b"MZ" and 64 <= pe_offset <= len(data) - 6, member
    assert data[pe_offset:pe_offset + 4] == b"PE\x00\x00", member
    machine = int.from_bytes(data[pe_offset + 4:pe_offset + 6], "little")
    assert machine == WINDOWS_PE_MACHINES[platform], f"Wrong PE machine {machine:#06x} for {member} ({platform})"


def verify(wheel: Path, sdist: Path) -> dict:
    require_assertions()
    version = release_version()
    platform = wheel.stem.rsplit("-", 1)[-1]
    vendor = json.loads((ROOT / "native/lingxi/VENDOR.json").read_text(encoding="utf-8"))
    checks = []
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        metadata_path, = [name for name in names if name.endswith(".dist-info/METADATA")]
        metadata = BytesParser().parsebytes(archive.read(metadata_path))
        assert metadata["Name"] == "documa" and metadata["Version"] == version
        assert not any("lingxi" in item.lower() for item in metadata.get_all("Requires-Dist", []))
        assert not any(name.startswith("lingxi/") for name in names)
        checks.append("private_namespace_without_public_lingxi_dependency")
        if platform in WINDOWS_PE_MACHINES:
            wheel_metadata_path = metadata_path.removesuffix("METADATA") + "WHEEL"
            wheel_metadata = BytesParser().parsebytes(archive.read(wheel_metadata_path))
            tag = wheel.stem.removeprefix(f"documa-{version}-")
            assert wheel_metadata.get_all("Tag") == [tag], f"Windows wheel metadata tag mismatch: {wheel.name}"
            checks.append("windows_wheel_metadata_matches_filename")
        for prefix in ("documa/_vendor/lingxi/_core", "rust_pdf/_native", "rust_office/_core"):
            native, = [name for name in names if name.startswith(prefix) and name.endswith((".pyd", ".so"))]
            data = archive.read(native)
            if platform in {"manylinux_2_28_aarch64", "manylinux_2_28_x86_64"}:
                assert data[:5] == b"\x7fELF\x02", native
                assert data[5] == 1, "Only little-endian ELF is supported"
                machine = int.from_bytes(data[18:20], "little")
                assert machine == (183 if platform.endswith("aarch64") else 62), native
            elif platform in WINDOWS_PE_MACHINES:
                assert native.endswith(".pyd"), native
                verify_windows_binary(data, platform, native)
            else:
                raise AssertionError(f"Unvalidated release architecture: {wheel.name}")
        checks.append("three_native_extensions")
        checks.append("native_binary_architecture_matches_wheel")
        prefix = "documa/_vendor/lingxi/assets/"
        assert {item.filename[len(prefix):] for item in archive.infolist()
                if item.filename.startswith(prefix) and not item.is_dir()} == set(vendor["models"])
        for name, digest in vendor["models"].items():
            assert hashlib.sha256(archive.read(prefix + name)).hexdigest() == digest, name
        checks.append("wheel_approved_model_hashes")
        for license_name in ("LICENSE", "ASSETS.md"):
            assert any(name.endswith(f"licenses/native/lingxi/{license_name}") for name in names)
        checks.append("lingxi_license_and_model_authorization")
        source_paths = {path.relative_to(ROOT / "src").as_posix(): path for path in (ROOT / "src/documa").rglob("*.py")}
        assert {name for name in names if name.startswith("documa/") and name.endswith(".py")} == set(source_paths)
        for name, path in source_paths.items():
            assert archive.read(name) == path.read_bytes(), f"Stale build cache: {name}"
        checks.append("wheel_python_source_exact_match")
        assert archive.testzip() is None

    with tarfile.open(sdist, "r:gz") as archive:
        names = set(archive.getnames())
        prefix = f"documa-{version}/"
        for name in ("Cargo.toml", "Cargo.lock", "VENDOR.json", "LICENSE", "ASSETS.md", "verify.py"):
            assert prefix + "native/lingxi/" + name in names
        for crate in ("lingxi-core", "lingxi-py"):
            assert prefix + f"native/lingxi/crates/{crate}/src/lib.rs" in names
        for name, digest in vendor["models"].items():
            stream = archive.extractfile(prefix + "src/documa/_vendor/lingxi/assets/" + name)
            assert stream is not None and hashlib.sha256(stream.read()).hexdigest() == digest
        assert not any("/target/" in name or "/.corpus-work/" in name for name in names)
        checks.append("sdist_native_source_lockfile_and_approved_models")
        checked_sources = set()
        # Walk in physical tar order: random reads in a compressed archive
        # repeatedly decompress the bundled models and become quadratic.
        for member in archive.getmembers():
            name = member.name
            relative = name.removeprefix(prefix)
            source = ROOT / relative
            if relative.startswith(("src/", "native/")) and source.suffix in {".py", ".rs", ".toml", ".lock"}:
                assert archive.extractfile(name).read() == source.read_bytes(), f"Stale sdist source: {relative}"
                checked_sources.add(relative)
        assert {"src/" + name for name in source_paths} <= checked_sources
        checks.append("sdist_python_and_native_source_exact_match")
    return {"status": "PASS", "wheel": wheel.name, "sdist": sdist.name, "checks": checks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("sdist", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.wheel, args.sdist), ensure_ascii=False, indent=2))

"""Check current architecture documentation against the active tool and release contracts."""

from __future__ import annotations

from argparse import ArgumentParser, _SubParsersAction
from pathlib import Path
import re
from os.path import relpath
import sys
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
CURRENT = Path("docs/documa/architecture-current.md")
MARKER = "<!-- documa:architecture-current -->"
START = "<!-- documa:runtime-inventory:start -->"
END = "<!-- documa:runtime-inventory:end -->"
LINK = re.compile(r"\[[^\]\n]*\]\((<[^>]+>|[^\s()]+)(?:\s+\"[^\"]*\")?\)")


def _cli_commands(parser: ArgumentParser, prefix: str = "") -> list[str]:
    names = []
    for action in parser._actions:
        if isinstance(action, _SubParsersAction):
            for name, child in action.choices.items():
                command = " ".join(filter(None, (prefix, name)))
                children = _cli_commands(child, command)
                names.extend(children or [command])
    return names


def inventory(root: Path = ROOT) -> str:
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from documa.cli import build_parser
    from documa.interfaces.tool_catalog import TOOL_SPECS
    from scripts.verify_release_artifacts import REQUIRED_WHEEL_TAGS

    project = (root / "pyproject.toml").read_text(encoding="utf-8")
    version, = re.findall(r'^version = "([^"]+)"$', project, flags=re.M)
    runtime, = re.findall(r'^requires-python = "([^"]+)"$', project, flags=re.M)
    profiles = ("agent", "advanced", "admin")
    rows = [
        f"套件 version @@@{version}@@@，Python 宣告 @@@{runtime}@@@。",
        "",
        "### 預建 wheel",
        "",
        *[f"- @@@{tag}@@@" for tag in sorted(REQUIRED_WHEEL_TAGS)],
        "",
        "### CLI 指令",
        "",
        ", ".join(f"@@@{command}@@@" for command in sorted(_cli_commands(build_parser()))),
        "",
        "### 工具與 profile",
        "",
        "| Documa tool | Python | CLI | MCP | Profiles |",
        "| --- | --- | --- | --- | --- |",
    ]
    for spec in TOOL_SPECS:
        listed = ", ".join(profile for profile in profiles if profile in spec.profiles)
        command = f"@@@{spec.cli_mapping.group + ' ' if spec.cli_mapping.group else ''}{spec.cli_mapping.command}@@@" if spec.cli_mapping else "—"
        rows.append(
            f"| @@@{spec.name}@@@ | @@@{spec.handler_name}@@@ | {command} | "
            f"{'發布' if spec.mcp_order is not None else '—'} | {listed} |"
        )
    return "\n".join(rows).replace("@@@", chr(96))


def validate_inventory(text: str, expected: str) -> None:
    if text.count(MARKER) != 1:
        raise ValueError("The current architecture marker must occur exactly once.")
    if text.count(START) != 1 or text.count(END) != 1:
        raise ValueError("The runtime inventory boundaries must occur exactly once.")
    _, block = text.split(START, 1)
    current, separator, _ = block.partition(END)
    if not separator or current.strip() != expected.strip():
        raise ValueError("The current runtime inventory differs from the published interfaces or wheel matrix.")


def validate_links(text: str, filename: Path, root: Path) -> None:
    content = re.sub(r"(?ms)^\s*@@@FENCE@@@.*?^\s*@@@FENCE@@@\s*$", "", text.replace(chr(96) * 3, "@@@FENCE@@@"))
    for match in LINK.finditer(content):
        destination = match[1].strip("<>")
        location = urlsplit(destination)
        if location.scheme or location.netloc or not location.path:
            continue
        target = (filename.parent / unquote(location.path)).resolve()
        if not target.is_relative_to(root) or not target.exists():
            raise ValueError(f"{filename.relative_to(root)} has a broken local link: {destination}")


def verify(root: Path = ROOT) -> None:
    current = root / CURRENT
    validate_inventory(current.read_text(encoding="utf-8"), inventory(root))
    for path in (
        Path("README.md"), Path("docs/documa/architecture.md"), Path("docs/documa/install-0.9.0.md"),
    ):
        document = root / path
        text = document.read_text(encoding="utf-8")
        expected = Path(relpath(current, document.parent)).as_posix()
        if not any(urlsplit(match[1].strip("<>")).path == expected for match in LINK.finditer(text)):
            raise ValueError(f"{path} must link to {CURRENT}.")
        validate_links(text, document, root)
    for path in (CURRENT, Path("docs/spec/reliability-p0-p2/implementation-evidence.md")):
        validate_links((root/path).read_text(encoding="utf-8"), root/path, root)


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--print-inventory", action="store_true")
    args = parser.parse_args()
    if args.print_inventory:
        print(inventory())
    else:
        verify()
        print("PASS current architecture marker, public interfaces, wheel matrix, and documentation links")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

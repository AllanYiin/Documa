"""Asset storage for page previews and extracted document images."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_asset_name(name: str) -> str:
    """Return a filesystem-safe asset filename segment."""

    cleaned = _SAFE_NAME_RE.sub("_", name).strip("._")
    return cleaned or "asset"


@dataclass(slots=True)
class AssetStore:
    root: Path

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.root.mkdir(parents=True, exist_ok=True)

    def write_bytes(self, relative_path: str | Path, data: bytes) -> str:
        """Write bytes under the asset root and return the relative asset ref."""

        relative = self._relative_path(relative_path)
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return relative.as_posix()

    def write_content_addressed_bytes(self, relative_path: str | Path, data: bytes) -> str:
        """Publish verified content without replacing a different nonempty asset."""
        relative = self._relative_path(relative_path)
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)

        def already_present() -> bool:
            if path.is_symlink():
                raise ValueError("Asset destination is a symbolic link.")
            try:
                existing = path.open("rb")
            except FileNotFoundError:
                return False
            with existing:
                contents = memoryview(data)
                position = 0
                for chunk in iter(lambda: existing.read(1024 * 1024), b""):
                    if chunk != contents[position : position + len(chunk)]:
                        raise ValueError("Existing asset contains different content.")
                    position += len(chunk)
                if position not in (0, len(data)):
                    raise ValueError("Existing asset contains different content.")
                return position == len(data)

        if already_present():
            return relative.as_posix()

        temporary: Path | None = None
        try:
            with NamedTemporaryFile(dir=path.parent, prefix=".asset-", delete=False) as output:
                temporary = Path(output.name)
                output.write(data)
                output.flush()
            if not already_present():
                temporary.replace(path)
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
        return relative.as_posix()

    def write_text(self, relative_path: str | Path, text: str) -> str:
        """Write UTF-8 text under the asset root and return the relative ref."""

        relative = self._relative_path(relative_path)
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return relative.as_posix()

    @staticmethod
    def _relative_path(relative_path: str | Path) -> Path:
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe asset path: {relative_path}")
        return relative


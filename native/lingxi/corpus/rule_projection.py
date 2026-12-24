"""Project the native numeric winner onto training annotations without changing their source."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from bisect import bisect_left
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from typing import Any, Callable, Iterator, Mapping, Sequence

from corpus.retokenize import CanonicalToken


RUNTIME_ASSETS = ("dict.bin", "hmm_bmes.bin", "hmm_pos.bin")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def add_projection_arguments(parser: Any) -> None:
    parser.add_argument(
        "--rule-assets", type=Path, help="固定的基線模型資產；指定即啟用與推論對齊的規則投影"
    )
    parser.add_argument(
        "--rule-segmenter", type=Path, help="基線 LingXi CLI；預設使用本 repo 的 target/release"
    )


@contextmanager
def open_rule_projector(
    settings: Mapping[str, Any] | None,
    assets: Path | None,
    executable: Path | None,
) -> Iterator[RuleProjector | None]:
    if assets is None:
        if executable is not None:
            raise ValueError("--rule-segmenter 需搭配 --rule-assets")
        yield None
        return
    if settings is None:
        raise ValueError("規則投影需要 --number-settings-from 指定 v2 主詞典")
    assets = assets.resolve()
    root = Path(__file__).resolve().parents[1]
    executable = (executable or root / "target" / "release" / ("lingxi.exe" if os.name == "nt" else "lingxi")).resolve()
    paths = [assets / name for name in RUNTIME_ASSETS]
    if not executable.is_file() or any(not path.is_file() for path in paths):
        raise FileNotFoundError("規則投影需要基線 LingXi CLI 與完整模型資產")
    settings_bytes = json.dumps(
        dict(settings), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    fingerprint = {
        "mode": "native-winner",
        "settings_sha256": hashlib.sha256(settings_bytes).hexdigest(),
        "cli_sha256": sha256(executable),
        "assets": {path.name: sha256(path) for path in paths},
    }
    with TemporaryDirectory(prefix="lingxi-rules-") as directory, TemporaryFile() as errors:
        config = Path(directory) / "number-settings.json"
        config.write_bytes(settings_bytes)
        command = [
            str(executable), "--assets", str(assets), "--format", "jsonl",
            "--number-settings", str(config), "--number-diagnostics", "--number-requests",
        ]
        with subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
            text=True, encoding="utf-8", cwd=root,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        ) as process:
            def request(text: str) -> Mapping[str, Any]:
                try:
                    process.stdin.write(json.dumps({"text": text}, ensure_ascii=False) + "\n")
                    process.stdin.flush()
                    line = process.stdout.readline()
                except (OSError, ValueError) as exc:
                    raise RuntimeError("LingXi 規則投影無法通訊") from exc
                if not line:
                    process.wait()
                    errors.seek(0)
                    message = errors.read(4096).decode("utf-8", errors="replace").strip()
                    raise RuntimeError(f"LingXi 規則投影提前結束：{message}")
                value = json.loads(line)
                if not isinstance(value, dict) or not isinstance(value.get("candidates"), list):
                    raise ValueError("LingXi 規則診斷回應格式錯誤")
                return value

            try:
                yield RuleProjector(request, fingerprint)
                process.stdin.close()
                if process.wait(timeout=10):
                    raise RuntimeError("LingXi 規則投影程序結束失敗")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()


class RuleProjector:
    def __init__(
        self, request: Callable[[str], Mapping[str, Any]],
        fingerprint: Mapping[str, Any] | None = None,
    ) -> None:
        self.request = request
        self.fingerprint = dict(fingerprint or {})
        self.generated: Counter[str] = Counter()
        self.conflicts: Counter[str] = Counter()

    def report(self) -> dict[str, Any]:
        return {
            **self.fingerprint,
            "generated_count": dict(sorted(self.generated.items())),
            "retained_conflicts": dict(sorted(self.conflicts.items())),
        }

    def project(
        self, text: str, original: Sequence[CanonicalToken], *,
        gold: bool = False, protected: Sequence[tuple[int, int]] = (),
        tag_aliases: Mapping[str, str] | None = None,
    ) -> list[CanonicalToken]:
        reply = self.request(text)
        tokens = reply.get("tokens")
        if not isinstance(tokens, list):
            raise ValueError("LingXi 規則診斷回應缺少詞段")
        selected = [token for token in tokens if token.get("ruleId")]
        if not selected:
            return list(original)
        offsets = {0: 0}
        byte_end = 0
        for index, char in enumerate(text, start=1):
            byte_end += len(char.encode("utf-8"))
            offsets[byte_end] = index

        starts = [token.start for token in original]
        ends = [token.end for token in original]
        replacements: dict[int, tuple[int, CanonicalToken]] = {}
        last_end = 0
        for hit in selected:
            start, end = offsets.get(hit.get("s")), offsets.get(hit.get("e"))
            if start is None or end is None or not last_end <= start < end or hit.get("w") != text[start:end]:
                raise ValueError("LingXi 規則回傳的位元組邊界無法對應原文")
            last_end = end
            first = bisect_left(starts, start)
            last = bisect_left(ends, end)
            if first >= len(original) or last >= len(original) or first > last or (
                starts[first] != start or ends[last] != end
            ):
                self.conflicts["annotation_boundary"] += 1
                continue
            covered = original[first : last + 1]
            if any(token.reason == "named-entity" for token in covered) or any(
                left < end and start < right for left, right in protected
            ):
                self.conflicts["protected_annotation"] += 1
                continue
            tag = hit.get("t")
            comparable_tags = {tag}
            if tag_aliases and tag in tag_aliases:
                comparable_tags.add(tag_aliases[tag])
            if gold and (len(covered) != 1 or covered[0].pos not in comparable_tags):
                self.conflicts["reviewed_annotation"] += 1
                continue
            if any(text[left.end : right.start].strip() for left, right in zip(covered, covered[1:])):
                self.conflicts["annotation_gap"] += 1
                continue
            self.generated[hit["ruleId"]] += 1
            replacements[first] = (
                last + 1,
                CanonicalToken(text[start:end], tag, start, end,
                               reason="number-rule", dictionary_eligible=False),
            )

        output: list[CanonicalToken] = []
        index = 0
        while index < len(original):
            if index in replacements:
                index, projected = replacements[index]
                output.append(projected)
            else:
                output.append(original[index])
                index += 1
        return output

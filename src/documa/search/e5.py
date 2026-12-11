"""Local E5 encoder. Loading and inference use explicitly supplied files only."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path


def _file_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class E5Encoder:
    """Mean-pool and normalize an E5 ONNX model's last hidden state."""

    def __init__(self, model: Path, tokenizer: Path, *, max_tokens: int = 256):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        if not 64 <= max_tokens <= 512:
            raise ValueError("max_tokens must be between 64 and 512")
        self._np = np
        self._tokenizer = Tokenizer.from_file(str(tokenizer))
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()
        self._max_tokens = max_tokens
        self._pad_id = self._tokenizer.token_to_id("<pad>")
        if self._pad_id is None:
            raise ValueError("Expected an E5 tokenizer with a padding token")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self._session = ort.InferenceSession(
            str(model), sess_options=options, providers=["CPUExecutionProvider"],
        )
        self._inputs = {item.name for item in self._session.get_inputs()}
        outputs = {item.name: item for item in self._session.get_outputs()}
        output = outputs.get("last_hidden_state")
        if output is None or len(output.shape) != 3 or not isinstance(output.shape[-1], int):
            raise ValueError("Expected an E5 ONNX model with last_hidden_state output")
        self.dimensions = output.shape[-1]
        self.signature = f"e5-mean-l2-v1:{max_tokens}:{_file_hash(model)}:{_file_hash(tokenizer)}"

    def segment(self, heading: str, body: str) -> list[str]:
        heading_tokens = self._tokenizer.encode(heading, add_special_tokens=False)
        if len(heading_tokens.ids) > 32:
            heading = heading[: heading_tokens.offsets[31][1]]
        prompt = f"passage: {heading}\n" if heading else "passage: "
        room = self._max_tokens - len(self._tokenizer.encode(prompt).ids) - 8
        body_tokens = self._tokenizer.encode(body, add_special_tokens=False)
        segments = []
        for start in range(0, len(body_tokens.ids), room):
            end = min(len(body_tokens.ids), start + room)
            first = 0 if start == 0 else body_tokens.offsets[start][0]
            last = len(body) if end == len(body_tokens.ids) else body_tokens.offsets[end - 1][1]
            segments.append(prompt + body[first:last])
        return segments or [prompt.rstrip()]

    def encode_query(self, query: str):
        return self.encode_passages([f"query: {query}"])[0]

    def encode_passages(self, passages: list[str]):
        np = self._np
        encodings = self._tokenizer.encode_batch(passages)
        width = min(self._max_tokens, max(len(encoding.ids) for encoding in encodings))
        inputs = {
            "input_ids": np.full((len(passages), width), self._pad_id, dtype=np.int64),
            "attention_mask": np.zeros((len(passages), width), dtype=np.int64),
            "token_type_ids": np.zeros((len(passages), width), dtype=np.int64),
        }
        for row, encoding in enumerate(encodings):
            length = min(width, len(encoding.ids))
            inputs["input_ids"][row, :length] = encoding.ids[:length]
            inputs["attention_mask"][row, :length] = 1
        hidden, = self._session.run(["last_hidden_state"], {key: inputs[key] for key in self._inputs})
        mask = inputs["attention_mask"][:, :, None]
        pooled = (hidden * mask).sum(axis=1, dtype=np.float32) / mask.sum(axis=1)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        return (pooled / np.maximum(norms, 1e-12)).astype(np.float32)

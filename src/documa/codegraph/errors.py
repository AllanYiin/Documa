"""Code Graph errors shared by storage, sources, and graph readers."""

from __future__ import annotations

from documa.core.evidence import EvidenceReceipt


class CodeGraphError(ValueError):
    def __init__(
        self, code: str, message: str, *, receipt: EvidenceReceipt | None = None
    ):
        super().__init__(message)
        self.code = code
        self.receipt = receipt

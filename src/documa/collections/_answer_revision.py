"""Conservative change probe for open local Windows rollback-journal collections."""

from __future__ import annotations

import os
from threading import Lock


class RevisionProbe:
    """Compare bytes captured *under* a validated SQLite read transaction.

    A normal Windows FileIO reader shares reads and writes but not delete/replace.
    Only use this for local paths. On POSIX closing an unrelated descriptor can
    release process-wide SQLite locks, so keep all I/O there inside SQLite.
    """

    def __init__(self, stream, prefix):
        self._file = stream
        self._prefix = prefix
        self._lock = Lock()

    @classmethod
    def capture(cls, conn, path, generation):
        if os.name != "nt" or path.drive.startswith("\\\\") or not conn.in_transaction:
            return None
        if conn.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            return None
        size = conn.execute("PRAGMA page_size").fetchone()[0]
        root = conn.execute("SELECT rootpage FROM sqlite_schema WHERE name='packed_header'").fetchone()[0]
        # SQLite increments the file change counter on rollback-journal commits.
        # Also compare the entire leaf holding the container UUID and generation.
        if root != 2 or path.resolve() != path:
            return None
        stream = None
        try:
            stream = path.open("rb", buffering=0)
            prefix = stream.read(2 * size)
            if (
                len(prefix) != 2 * size
                or prefix[18:20] != b"\x01\x01"
                or prefix[24:28] != prefix[92:96]
                or prefix[size] != 13
                or generation.split(":")[0].encode("utf8") not in prefix[size:]
            ):
                return None
            probe = cls(stream, prefix)
            stream = None
            return probe
        except OSError:
            return None
        finally:
            if stream is not None:
                stream.close()

    def unchanged(self):
        # Only compare to a known committed revision, never decode new values
        # outside SQLite. Any difference, WAL switch or I/O failure takes the
        # transactional path, including writes that might still roll back.
        with self._lock:
            if self._file.closed:
                return False
            try:
                self._file.seek(0)
                return self._file.read(len(self._prefix)) == self._prefix
            except OSError:
                return False

    def close(self):
        with self._lock:
            self._file.close()

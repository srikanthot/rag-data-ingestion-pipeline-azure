"""Document registry and reconciliation.

The registry remembers every source file the pipeline has seen (by path and
content hash). Each run reconciles the inbox against it:

* **added**     new path            -> extract and chunk
* **changed**   same path, new hash -> re-extract, old chunks are replaced
* **deleted**   path gone           -> its chunks are withdrawn from the index
* **unchanged** same path and hash  -> cached chunks are reused (no re-OCR)

This makes ingestion idempotent: running the pipeline twice on the same inbox
produces the same published set and does no extraction work the second time.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ragdq.ingest.chunker import sha256_file
from ragdq.models import Chunk


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Entry:
    source_file: str
    sha256: str
    first_seen: str
    last_ingested: str
    manifest: dict = field(default_factory=dict)


@dataclass
class Reconciliation:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class Registry:
    def __init__(self, path: Path, cache_dir: Path):
        self.path = path
        self.cache_dir = cache_dir
        self.entries: dict[str, Entry] = {}
        if path.exists():
            raw = json.loads(path.read_text())
            self.entries = {k: Entry(**v) for k, v in raw.items()}

    def reconcile(self, inbox: Path) -> tuple[Reconciliation, dict[str, str]]:
        """Compare the inbox with the registry. Returns the diff and current hashes."""
        current = {p.name: sha256_file(p) for p in sorted(inbox.glob("*.pdf"))}
        r = Reconciliation()
        for name, sha in current.items():
            if name not in self.entries:
                r.added.append(name)
            elif self.entries[name].sha256 != sha:
                r.changed.append(name)
            else:
                r.unchanged.append(name)
        r.deleted = sorted(set(self.entries) - set(current))
        return r, current

    # ---- chunk cache keyed by content hash ------------------------------ #
    def _cache_file(self, sha: str) -> Path:
        return self.cache_dir / f"{sha}.jsonl"

    def cached_chunks(self, sha: str) -> list[Chunk] | None:
        f = self._cache_file(sha)
        if not f.exists():
            return None
        return [Chunk.from_dict(json.loads(line)) for line in f.open(encoding="utf-8")]

    def store(self, name: str, sha: str, chunks: list[Chunk], manifest: dict) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with self._cache_file(sha).open("w", encoding="utf-8") as f:
            for c in chunks:
                f.write(json.dumps(c.to_dict()) + "\n")
        prev = self.entries.get(name)
        self.entries[name] = Entry(name, sha, prev.first_seen if prev else _now(), _now(), manifest)

    def remove(self, name: str) -> None:
        self.entries.pop(name, None)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({k: asdict(v) for k, v in self.entries.items()}, indent=2))

"""One pipeline run: reconcile -> extract (incremental) -> check -> gate ->
publish -> report.

    python -m ragdq.cli run
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from ragdq.checks.rules import Doc
from ragdq.config import Settings
from ragdq.gates import GateResult, evaluate, summarize
from ragdq.ingest.chunker import chunk_document
from ragdq.registry import Registry

log = logging.getLogger(__name__)


def _load_docs(s: Settings, registry: Registry, hashes: dict[str, str], to_extract: set[str]) -> list[Doc]:
    docs = []
    for name, sha in hashes.items():
        cached = None if name in to_extract else registry.cached_chunks(sha)
        if cached is not None and name in registry.entries:
            docs.append(Doc(name, sha, registry.entries[name].manifest, cached))
            continue
        log.info("extracting %s", name)
        chunks, manifest = chunk_document(s.inbox / name, s.figures_dir, s.ocr_dpi)
        registry.store(name, sha, chunks, manifest)
        docs.append(Doc(name, sha, manifest, chunks))
    return docs


def write_published(result: GateResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for c in result.published:
            f.write(json.dumps(c.to_dict()) + "\n")


def run(s: Settings, today: date | None = None) -> dict:
    today = today or date.today()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    if not s.inbox.exists() or not any(s.inbox.glob("*.pdf")):
        raise FileNotFoundError(f"No PDFs in {s.inbox}. Run `python -m ragdq.cli generate` first.")

    registry = Registry(s.registry_path, s.work / "chunk_cache")
    recon, hashes = registry.reconcile(s.inbox)
    for name in recon.deleted:
        registry.remove(name)
    docs = _load_docs(s, registry, hashes, set(recon.added) | set(recon.changed))
    registry.save()

    result = evaluate(docs, s.thresholds, today, s.redact_pii)
    write_published(result, s.published_path)

    uploaded = None
    if s.publish_target == "azure":
        from ragdq.azure.search_publisher import publish_to_azure_search

        uploaded = publish_to_azure_search(result.published, recon, s)

    report = {
        "run_id": run_id,
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "as_of": today.isoformat(),
        "thresholds": asdict(s.thresholds),
        "reconciliation": recon.to_dict(),
        "summary": summarize(result),
        "decisions": {k: asdict(v) for k, v in sorted(result.decisions.items())},
        "issues": [i.to_dict() for i in result.issues],
        "lineage": [
            {
                "source_file": d.source_file,
                "sha256": d.sha256,
                "doc_id": d.doc_id,
                "revision": d.revision,
                "status": result.decisions[d.source_file].status,
                "chunks_extracted": len(d.chunks),
                "chunks_published": len(result.decisions[d.source_file].published_chunks),
                "published_to": str(s.published_path) + (" + azure-search" if uploaded is not None else ""),
            }
            for d in docs
        ],
    }
    s.runs_dir.mkdir(parents=True, exist_ok=True)
    (s.runs_dir / f"{run_id}.json").write_text(json.dumps(report, indent=2))
    (s.runs_dir / "latest.json").write_text(json.dumps(report, indent=2))
    from ragdq.report import write_html

    write_html(report, s.runs_dir / "latest.html")
    return report


def history(s: Settings) -> list[dict]:
    runs = []
    for f in sorted(s.runs_dir.glob("*.json")):
        if f.name == "latest.json":
            continue
        r = json.loads(f.read_text())
        runs.append(
            {
                "run_id": r["run_id"],
                "run_at": r["run_at"],
                **r["summary"]["issues"],
                "published_chunks": r["summary"]["published_chunks"],
            }
        )
    return runs

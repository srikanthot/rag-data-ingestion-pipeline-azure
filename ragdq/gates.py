"""Quality gates: turn issues into publish decisions.

Policy
------
* A document with a CRITICAL document-level issue (missing metadata, unusable
  OCR, invalid chunks) is **quarantined**: nothing from it is published.
* Byte-identical copies are published once; the copies are marked **duplicate**.
* Older revisions of the same document id are **superseded**.
* Corpus checks (conflicts, near-duplicates) run only on documents that passed
  the document gates, so a quarantined or superseded file cannot create noise.
* Table rows involved in a **conflict** are held back from every document in
  the conflict until an owner resolves it; the rest of each document publishes.
* Personal contact details are redacted in published chunks.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from ragdq.checks.rules import (
    EMAIL_RE,
    PHONE_RE,
    Doc,
    find_conflicts,
    find_duplicate_documents,
    find_near_duplicate_chunks,
    find_superseded,
    run_document_checks,
)
from ragdq.config import Thresholds
from ragdq.models import Chunk, Issue, Severity

DOC_BLOCKING = {"metadata", "ocr_confidence", "chunk_schema"}


@dataclass
class Decision:
    source_file: str
    doc_id: str | None
    revision: str | None
    status: str  # published | quarantined | duplicate | superseded
    reasons: list[str] = field(default_factory=list)
    published_chunks: list[str] = field(default_factory=list)
    held_chunks: dict[str, str] = field(default_factory=dict)  # chunk_id -> reason
    score: int = 100


@dataclass
class GateResult:
    issues: list[Issue]
    decisions: dict[str, Decision]
    published: list[Chunk]


def redact(text: str) -> str:
    text = EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    return PHONE_RE.sub("[REDACTED_PHONE]", text)


def evaluate(docs: list[Doc], t: Thresholds, today: date, redact_pii: bool = True) -> GateResult:
    issues: list[Issue] = []
    decisions: dict[str, Decision] = {
        d.source_file: Decision(d.source_file, d.doc_id, d.revision, "published") for d in docs
    }

    for d in docs:
        doc_issues = run_document_checks(d, t, today)
        issues += doc_issues
        blocking = [i for i in doc_issues if i.severity == Severity.CRITICAL and i.check in DOC_BLOCKING]
        if blocking:
            decisions[d.source_file].status = "quarantined"
            decisions[d.source_file].reasons += [i.message for i in blocking]

    for i in find_duplicate_documents(docs):
        issues.append(i)
        dec = decisions[i.source_file]
        if dec.status == "published":
            dec.status = "duplicate"
        dec.reasons.append(i.message)

    candidates = [d for d in docs if decisions[d.source_file].status == "published"]
    for i in find_superseded(candidates):
        issues.append(i)
        decisions[i.source_file].status = "superseded"
        decisions[i.source_file].reasons.append(i.message)

    active = [d for d in docs if decisions[d.source_file].status == "published"]
    held: dict[str, str] = {}
    for i in find_conflicts(active):
        issues.append(i)
        for cid in i.chunk_ids:
            held[cid] = f"conflict: {i.details['column']} for {i.details['row_key']}"
    for i in find_near_duplicate_chunks(active, t.near_duplicate_jaccard):
        issues.append(i)
        held.setdefault(i.details["dropped"], f"near-duplicate of {i.details['kept']}")

    published: list[Chunk] = []
    for d in active:
        dec = decisions[d.source_file]
        for c in d.chunks:
            if c.chunk_id in held:
                dec.held_chunks[c.chunk_id] = held[c.chunk_id]
                continue
            out = replace(c, content=redact(c.content)) if redact_pii else c
            published.append(out)
            dec.published_chunks.append(c.chunk_id)

    # quality score per source file: 100 - 25 per critical - 5 per warning
    for d in docs:
        mine = [
            i
            for i in issues
            if i.source_file == d.source_file
            or (i.source_file is None and set(i.chunk_ids) & {c.chunk_id for c in d.chunks})
        ]
        crit = sum(i.severity == Severity.CRITICAL for i in mine)
        warn = sum(i.severity == Severity.WARNING for i in mine)
        decisions[d.source_file].score = max(0, 100 - 25 * crit - 5 * warn)
    return GateResult(issues, decisions, published)


def summarize(result: GateResult) -> dict:
    by_status: dict[str, int] = {}
    for d in result.decisions.values():
        by_status[d.status] = by_status.get(d.status, 0) + 1
    by_check: dict[str, dict[str, int]] = {}
    for i in result.issues:
        by_check.setdefault(i.check, {}).setdefault(str(i.severity), 0)
        by_check[i.check][str(i.severity)] += 1
    scored = [d.score for d in result.decisions.values() if d.status == "published"]
    return {
        "documents": len(result.decisions),
        "by_status": by_status,
        "issues": {
            "critical": sum(i.severity == Severity.CRITICAL for i in result.issues),
            "warning": sum(i.severity == Severity.WARNING for i in result.issues),
            "info": sum(i.severity == Severity.INFO for i in result.issues),
        },
        "issues_by_check": by_check,
        "published_chunks": len(result.published),
        "held_chunks": sum(len(d.held_chunks) for d in result.decisions.values()),
        "mean_published_score": round(sum(scored) / len(scored), 1) if scored else None,
    }

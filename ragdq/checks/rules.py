"""Data-quality checks for a RAG knowledge base.

Each check looks at one quality dimension and returns `Issue`s. Checks never
change data; deciding what to publish is the job of `ragdq.gates`.

Dimensions covered
------------------
validity      metadata present, chunk schema valid, chunk length in range
accuracy      cross-document conflicting values, OCR confidence, doc-id mismatch
uniqueness    duplicate documents, near-duplicate chunks
freshness     superseded revisions, stale effective dates
integrity     broken table/figure/section references, empty pages, encoding damage
compliance    personal contact details (emails, phone numbers)
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from ragdq.config import Thresholds
from ragdq.ingest.chunker import DOC_ID_RE
from ragdq.models import Chunk, ChunkType, Issue, Severity

MOJIBAKE_RE = re.compile(r"(â€[™œ\x9d“”˜¦]|Ã[\xa0-\xbf]|Â[\xa0-\xbf ]|\ufffd)")
REF_RE = re.compile(r"\b(Table|Figure)\s+(\d+-\d+)\b")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")
PHONE_RE = re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b")
WORD_RE = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")


@dataclass
class Doc:
    """One source file with its extraction manifest and chunks."""

    source_file: str
    sha256: str
    manifest: dict
    chunks: list[Chunk]

    @property
    def doc_id(self) -> str | None:
        return self.manifest.get("doc_id")

    @property
    def revision(self) -> str | None:
        return self.manifest.get("revision")


def _issue(check, sev, msg, doc: Doc | None = None, chunks=(), **details) -> Issue:
    return Issue(
        check=check,
        severity=sev,
        message=msg,
        source_file=doc.source_file if doc else None,
        doc_id=doc.doc_id if doc else None,
        chunk_ids=[c.chunk_id for c in chunks],
        details=details,
    )


# --------------------------------------------------------------------------- #
# Document-level
# --------------------------------------------------------------------------- #
def check_metadata(doc: Doc, t: Thresholds) -> list[Issue]:
    missing = [k for k in ("doc_id", "revision") if not doc.manifest.get(k)]
    if missing:
        return [_issue("metadata", Severity.CRITICAL, f"missing {', '.join(missing)}", doc, missing=missing)]
    return []


def check_doc_id_matches_filename(doc: Doc, t: Thresholds) -> list[Issue]:
    m = DOC_ID_RE.search(doc.source_file)
    if m and doc.doc_id and m.group(1) != doc.doc_id:
        return [
            _issue(
                "doc_id_mismatch",
                Severity.WARNING,
                f"file name says {m.group(1)} but the document says {doc.doc_id} (OCR misread or mislabeled file)",
                doc,
                filename_id=m.group(1),
                content_id=doc.doc_id,
            )
        ]
    return []


def check_ocr_confidence(doc: Doc, t: Thresholds) -> list[Issue]:
    issues = []
    for page, conf in doc.manifest.get("page_ocr_confidence", {}).items():
        if conf < t.min_ocr_confidence:
            sev, word = Severity.CRITICAL, "unusable"
        elif conf < t.warn_ocr_confidence:
            sev, word = Severity.WARNING, "low"
        else:
            continue
        issues.append(
            _issue(
                "ocr_confidence",
                sev,
                f"page {page} OCR confidence {conf} is {word}",
                doc,
                page=int(page),
                confidence=conf,
            )
        )
    return issues


def check_empty_pages(doc: Doc, t: Thresholds) -> list[Issue]:
    empty = [int(p) for p, n in doc.manifest.get("page_chunk_counts", {}).items() if n == 0]
    if empty:
        return [
            _issue("empty_pages", Severity.WARNING, f"pages with no extractable content: {empty}", doc, pages=empty)
        ]
    return []


def check_freshness(doc: Doc, t: Thresholds, today: date) -> list[Issue]:
    eff = doc.manifest.get("effective_date")
    if not eff:
        return [_issue("freshness", Severity.WARNING, "no effective date found", doc)]
    age = (today - date.fromisoformat(eff)).days / 365.25
    if age > t.max_age_years:
        return [
            _issue(
                "freshness",
                Severity.WARNING,
                f"effective {eff} is {age:.1f} years old (limit {t.max_age_years:g}); confirm it is still current",
                doc,
                effective_date=eff,
                age_years=round(age, 1),
            )
        ]
    return []


def check_encoding(doc: Doc, t: Thresholds) -> list[Issue]:
    bad = [c for c in doc.chunks if MOJIBAKE_RE.search(c.content)]
    if not bad:
        return []
    samples = sorted({m.group(0) for c in bad for m in MOJIBAKE_RE.finditer(c.content)})
    return [
        _issue(
            "encoding", Severity.WARNING, f"encoding damage {samples} in {len(bad)} chunk(s)", doc, bad, samples=samples
        )
    ]


def check_references(doc: Doc, t: Thresholds) -> list[Issue]:
    captions = {
        m.group(0)
        for c in doc.chunks
        if c.chunk_type in (ChunkType.TABLE, ChunkType.FIGURE)
        for m in [REF_RE.match(c.content)]
        if m
    }
    issues = []
    for c in doc.chunks:
        if c.chunk_type not in (ChunkType.TEXT, ChunkType.PROCEDURE):
            continue
        for m in REF_RE.finditer(c.content):
            if m.group(0) not in captions:
                issues.append(
                    _issue(
                        "broken_reference",
                        Severity.WARNING,
                        f"refers to {m.group(0)}, which is not in the document",
                        doc,
                        [c],
                        reference=m.group(0),
                    )
                )
    return issues


def check_pii(doc: Doc, t: Thresholds) -> list[Issue]:
    hits = [c for c in doc.chunks if EMAIL_RE.search(c.content) or PHONE_RE.search(c.content)]
    if not hits:
        return []
    kinds = sorted(
        {"email" for c in hits if EMAIL_RE.search(c.content)} | {"phone" for c in hits if PHONE_RE.search(c.content)}
    )
    return [
        _issue(
            "personal_data",
            Severity.WARNING,
            f"personal contact details ({', '.join(kinds)}) will be redacted",
            doc,
            hits,
            kinds=kinds,
        )
    ]


# --------------------------------------------------------------------------- #
# Chunk-level
# --------------------------------------------------------------------------- #
def check_chunk_schema(doc: Doc, t: Thresholds) -> list[Issue]:
    bad = [
        c for c in doc.chunks if not (c.chunk_id and c.content.strip() and c.page >= 1 and len(c.source_sha256) == 64)
    ]
    if bad:
        return [_issue("chunk_schema", Severity.CRITICAL, f"{len(bad)} chunk(s) missing required fields", doc, bad)]
    return []


def check_chunk_length(doc: Doc, t: Thresholds) -> list[Issue]:
    short = [c for c in doc.chunks if len(c.content.split()) < t.min_chunk_words]
    long = [c for c in doc.chunks if len(c.content.split()) > t.max_chunk_words]
    issues = []
    if short:
        issues.append(
            _issue(
                "chunk_length", Severity.WARNING, f"{len(short)} chunk(s) under {t.min_chunk_words} words", doc, short
            )
        )
    if long:
        issues.append(
            _issue("chunk_length", Severity.WARNING, f"{len(long)} chunk(s) over {t.max_chunk_words} words", doc, long)
        )
    return issues


DOC_CHECKS = [
    check_metadata,
    check_doc_id_matches_filename,
    check_ocr_confidence,
    check_empty_pages,
    check_encoding,
    check_references,
    check_pii,
    check_chunk_schema,
    check_chunk_length,
]


# --------------------------------------------------------------------------- #
# Corpus-level
# --------------------------------------------------------------------------- #
def find_duplicate_documents(docs: list[Doc]) -> list[Issue]:
    by_hash: dict[str, list[Doc]] = defaultdict(list)
    for d in docs:
        by_hash[d.sha256].append(d)
    issues = []
    for group in by_hash.values():
        if len(group) < 2:
            continue
        # keep the canonical file: not named like a copy, then the shortest name
        keep, *dups = sorted(group, key=lambda d: ("copy" in d.source_file.lower(), len(d.source_file), d.source_file))
        for d in dups:
            issues.append(
                _issue(
                    "duplicate_document",
                    Severity.CRITICAL,
                    f"byte-identical copy of {keep.source_file}",
                    d,
                    duplicate_of=keep.source_file,
                )
            )
    return issues


def _rev_key(rev: str) -> tuple:
    return (len(rev), rev)


def find_superseded(docs: list[Doc]) -> list[Issue]:
    by_id: dict[str, list[Doc]] = defaultdict(list)
    for d in docs:
        if d.doc_id and d.revision:
            by_id[d.doc_id].append(d)
    issues = []
    for doc_id, group in by_id.items():
        revs = {d.revision for d in group}
        if len(revs) < 2:
            continue
        latest = max(revs, key=_rev_key)
        for d in group:
            if d.revision != latest:
                issues.append(
                    _issue(
                        "superseded_revision",
                        Severity.INFO,
                        f"{doc_id} Rev {d.revision} is superseded by Rev {latest}; excluded from the index",
                        d,
                        latest_revision=latest,
                    )
                )
    return issues


def _row_facts(c: Chunk) -> dict[tuple[str, str, str], tuple[str, str]]:
    """'Caption (Title). kVA: 500; Bay-O-Net sensing fuse: C12 (40 A)' ->
    {('kva', '500', 'bayonetsensingfuse'): ('C12 (40 A)', 'Bay-O-Net sensing fuse')}"""
    _, _, body = c.content.partition("). ")
    pairs = [p.split(": ", 1) for p in body.split("; ") if ": " in p]
    if len(pairs) < 2:
        return {}

    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.lower())

    key_col, key_val = norm(pairs[0][0]), pairs[0][1].strip()
    return {(key_col, key_val, norm(h)): (v.strip(), h.strip()) for h, v in pairs[1:]}


def find_conflicts(docs: list[Doc]) -> list[Issue]:
    """Same row key + column, different value, in two different active documents."""
    seen: dict[tuple, list[tuple[str, Chunk, Doc, str, str]]] = defaultdict(list)
    for d in docs:
        for c in d.chunks:
            if c.chunk_type == ChunkType.TABLE_ROW:
                for key, (value, header) in _row_facts(c).items():
                    seen[key].append((value, c, d, header, c.content.partition("). ")[2].split(": ")[0]))
    issues = []
    for (_, key_val, _), entries in seen.items():
        values = {v.lower().replace(" ", "") for v, *_ in entries}
        doc_ids = {d.doc_id for _, _, d, _, _ in entries}
        if len(values) > 1 and len(doc_ids) > 1:
            header, key_header = entries[0][3], entries[0][4]
            listing = "; ".join(f"{d.doc_id} Rev {d.revision} p.{c.page}: {v}" for v, c, d, _, _ in entries)
            issues.append(
                Issue(
                    check="conflicting_values",
                    severity=Severity.CRITICAL,
                    message=f"'{header}' for {key_header} {key_val} disagrees across documents: {listing}",
                    chunk_ids=[c.chunk_id for _, c, *_ in entries],
                    details={
                        "row_key": f"{key_header} {key_val}",
                        "column": header,
                        "values": {f"{d.doc_id} Rev {d.revision}": v for v, _, d, _, _ in entries},
                    },
                )
            )
    return issues


def _shingles(text: str, k: int = 5) -> set[tuple[str, ...]]:
    words = WORD_RE.findall(text.lower())
    return {tuple(words[i : i + k]) for i in range(max(1, len(words) - k + 1))}


def find_near_duplicate_chunks(docs: list[Doc], threshold: float) -> list[Issue]:
    """Near-identical chunks across different documents (e.g. copied paragraphs)."""
    items = [(c, d, _shingles(c.content)) for d in docs for c in d.chunks if len(c.content.split()) >= 12]
    issues = []
    for i, (c1, d1, s1) in enumerate(items):
        for c2, d2, s2 in items[i + 1 :]:
            if d1.doc_id == d2.doc_id:
                continue
            inter = len(s1 & s2)
            if not inter:
                continue
            jac = inter / len(s1 | s2)
            if jac >= threshold:
                issues.append(
                    Issue(
                        "near_duplicate_chunk",
                        Severity.WARNING,
                        f"{c2.chunk_id} repeats {c1.chunk_id} (Jaccard {jac:.2f}); only the first is published",
                        d2.source_file,
                        d2.doc_id,
                        [c1.chunk_id, c2.chunk_id],
                        {"jaccard": round(jac, 3), "kept": c1.chunk_id, "dropped": c2.chunk_id},
                    )
                )
    return issues


def run_document_checks(doc: Doc, t: Thresholds, today: date) -> list[Issue]:
    issues = [i for check in DOC_CHECKS for i in check(doc, t)]
    return issues + check_freshness(doc, t, today)

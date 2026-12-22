from datetime import date

from conftest import issues_of

from ragdq.checks.rules import Doc, find_near_duplicate_chunks
from ragdq.config import Thresholds
from ragdq.models import Chunk, ChunkType


def test_missing_metadata_is_critical(report):
    hits = issues_of(report, "metadata")
    files = {i["source_file"] for i in hits}
    assert "field_notes_scan.pdf" in files
    assert all(i["severity"] == "critical" for i in hits)


def test_low_ocr_confidence_is_critical(report):
    hits = issues_of(report, "ocr_confidence")
    assert any(i["source_file"].startswith("CE-FS-051") and i["severity"] == "critical" for i in hits)
    # the good scan must not be flagged
    assert not any(i["source_file"].startswith("CE-FS-050") for i in hits)


def test_doc_id_mismatch(report):
    hits = issues_of(report, "doc_id_mismatch")
    gn = [i for i in hits if i["details"]["filename_id"] == "CE-GN-002"]
    assert gn and gn[0]["details"]["content_id"] == "CE-GN-020" and gn[0]["severity"] == "warning"


def test_crew_notes_defects(report):
    by_check = {i["check"] for i in report["issues"] if i["source_file"] == "CE-GN-001_RevA_crew_notes.pdf"}
    assert {"encoding", "broken_reference", "personal_data", "empty_pages", "freshness"} <= by_check
    refs = {i["details"]["reference"] for i in issues_of(report, "broken_reference")}
    assert {"Table 9-9", "Figure 7-2"} <= refs


def test_clean_documents_have_no_issues(report):
    clean = {"CE-FS-050_RevD_fuse_field_guide_SCANNED.pdf", "CE-SR-210_RevA_relay_breaker_maintenance.pdf"}
    assert not [i for i in report["issues"] if i["source_file"] in clean]


def test_duplicate_keeps_canonical_file(report):
    dup = issues_of(report, "duplicate_document")
    assert len(dup) == 1
    assert dup[0]["source_file"] == "CE-SR-210_RevA_copy_from_sharepoint.pdf"
    assert dup[0]["details"]["duplicate_of"] == "CE-SR-210_RevA_relay_breaker_maintenance.pdf"


def test_superseded_revision(report):
    sup = issues_of(report, "superseded_revision")
    assert [i["source_file"] for i in sup] == ["CE-DT-100_RevB_padmount_transformer.pdf"]


def test_conflict_between_documents(report):
    conflicts = issues_of(report, "conflicting_values")
    assert len(conflicts) == 1
    c = conflicts[0]
    assert c["details"]["column"] == "Bay-O-Net sensing fuse"
    assert c["details"]["values"] == {"CE-DT-100 Rev C": "C12 (40 A)", "CE-QR-105 Rev A": "C10 (25 A)"}


def test_superseded_revision_does_not_create_conflicts(report):
    # Rev B disagrees with Rev C on the same row, but Rev B is superseded
    for c in issues_of(report, "conflicting_values"):
        assert "CE-DT-100 Rev B" not in c["details"]["values"]


def _chunk(cid, doc_id, text):
    return Chunk(cid, doc_id, doc_id, "A", f"{doc_id}.pdf", "0" * 64, 1, ChunkType.TEXT, text)


def test_near_duplicate_chunks_across_documents():
    text = "Inspect the cutout body for cracks and tracking marks and replace any cutout with visible damage before closing"
    d1 = Doc("a.pdf", "1" * 64, {"doc_id": "X-AA-001"}, [_chunk("a1", "X-AA-001", text)])
    d2 = Doc("b.pdf", "2" * 64, {"doc_id": "X-AA-002"}, [_chunk("b1", "X-AA-002", text + ".")])
    d3 = Doc(
        "c.pdf",
        "3" * 64,
        {"doc_id": "X-AA-003"},
        [_chunk("c1", "X-AA-003", "Completely different text about relay settings and pickup values for feeders")],
    )
    issues = find_near_duplicate_chunks([d1, d2, d3], Thresholds().near_duplicate_jaccard)
    assert len(issues) == 1 and issues[0].details == {"jaccard": 1.0, "kept": "a1", "dropped": "b1"}


def test_freshness_threshold():
    from ragdq.checks.rules import check_freshness

    doc = Doc("x.pdf", "0" * 64, {"effective_date": "2020-01-01"}, [])
    assert check_freshness(doc, Thresholds(max_age_years=5), date(2024, 12, 31)) == []
    stale = check_freshness(doc, Thresholds(max_age_years=5), date(2026, 1, 2))
    assert stale and stale[0].details["age_years"] == 6.0

import json
import shutil

import pytest

from ragdq import pipeline
from ragdq.cli import main
from ragdq.report import to_markdown


def test_decisions(report):
    status = {k: v["status"] for k, v in report["decisions"].items()}
    assert status["CE-DT-100_RevC_padmount_transformer.pdf"] == "published"
    assert status["CE-DT-100_RevB_padmount_transformer.pdf"] == "superseded"
    assert status["CE-SR-210_RevA_copy_from_sharepoint.pdf"] == "duplicate"
    assert status["CE-FS-051_RevB_cutout_checklist_SCANNED.pdf"] == "quarantined"
    assert status["field_notes_scan.pdf"] == "quarantined"
    assert status["CE-GN-002_RevA_switching_checklist.pdf"] == "published"


def test_conflicting_rows_are_held_from_both_documents(report):
    held = {f: d["held_chunks"] for f, d in report["decisions"].items() if d["held_chunks"]}
    assert set(held) == {"CE-DT-100_RevC_padmount_transformer.pdf", "CE-QR-105_RevA_quick_reference_card.pdf"}
    assert all(r.startswith("conflict") for h in held.values() for r in h.values())


def test_published_set_is_clean(settings, report):
    rows = [json.loads(line) for line in settings.published_path.open()]
    assert rows
    text = " ".join(r["content"] for r in rows)
    assert "jordan.avery@" not in text and "214-555-0142" not in text
    assert "[REDACTED_EMAIL]" in text and "[REDACTED_PHONE]" in text
    assert {r["doc_id"] for r in rows} == {"CE-DT-100", "CE-FS-050", "CE-GN-001", "CE-GN-020", "CE-QR-105", "CE-SR-210"}
    assert all(r["revision"] != "B" for r in rows if r["doc_id"] == "CE-DT-100")
    held = {c for d in report["decisions"].values() for c in d["held_chunks"]}
    assert not held & {r["chunk_id"] for r in rows}


def test_scores(report):
    d = report["decisions"]
    assert d["CE-SR-210_RevA_relay_breaker_maintenance.pdf"]["score"] == 100
    assert d["CE-GN-001_RevA_crew_notes.pdf"]["score"] < 100


def test_lineage_and_report_files(settings, report):
    assert len(report["lineage"]) == 10
    assert (settings.runs_dir / "latest.html").read_text().count(report["run_id"]) >= 1
    md = to_markdown(report)
    assert "conflicting_values" in md and md.startswith("## Quality report")


def test_incremental_run_reuses_cache(fresh_settings, monkeypatch):
    first = pipeline.run(fresh_settings)
    assert len(first["reconciliation"]["added"]) == 10

    def boom(*a, **k):
        raise AssertionError("unchanged files must not be re-extracted")

    monkeypatch.setattr(pipeline, "chunk_document", boom)
    second = pipeline.run(fresh_settings)
    assert len(second["reconciliation"]["unchanged"]) == 10
    assert second["summary"]["published_chunks"] == first["summary"]["published_chunks"]


def test_deleted_file_is_withdrawn(fresh_settings):
    pipeline.run(fresh_settings)
    (fresh_settings.inbox / "CE-QR-105_RevA_quick_reference_card.pdf").unlink()
    rep = pipeline.run(fresh_settings)
    assert rep["reconciliation"]["deleted"] == ["CE-QR-105_RevA_quick_reference_card.pdf"]
    # with the contradicting card gone, the conflict disappears and the row is published again
    assert not [i for i in rep["issues"] if i["check"] == "conflicting_values"]
    ids = {json.loads(line)["doc_id"] for line in fresh_settings.published_path.open()}
    assert "CE-QR-105" not in ids


def test_changed_file_is_reextracted(fresh_settings, corpus_dir):
    pipeline.run(fresh_settings)
    target = fresh_settings.inbox / "CE-FS-050_RevD_fuse_field_guide_SCANNED.pdf"
    shutil.copyfile(corpus_dir / "CE-QR-105_RevA_quick_reference_card.pdf", target)
    rep = pipeline.run(fresh_settings)
    assert rep["reconciliation"]["changed"] == ["CE-FS-050_RevD_fuse_field_guide_SCANNED.pdf"]


def test_cli_fail_on_critical(fresh_settings, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(fresh_settings.data_dir))
    with pytest.raises(SystemExit) as exc:
        main(["run", "--fail-on", "critical", "--as-of", "2026-12-01"])
    assert exc.value.code == 1


def test_empty_inbox(tmp_path):
    from dataclasses import replace

    from ragdq.config import Settings

    with pytest.raises(FileNotFoundError):
        pipeline.run(replace(Settings(), data_dir=tmp_path))

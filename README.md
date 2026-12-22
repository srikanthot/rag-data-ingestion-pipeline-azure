# RAG Data Ingestion with Quality Gates (Azure)

[![ci](https://github.com/srikanthot/rag-data-ingestion-pipeline-azure/actions/workflows/ci.yml/badge.svg)](https://github.com/srikanthot/rag-data-ingestion-pipeline-azure/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)
![license](https://img.shields.io/badge/license-MIT-lightgrey)

A document ingestion pipeline for RAG knowledge bases that **checks the data before it reaches the index**. Duplicates, superseded revisions, contradicting documents, unreadable scans, missing metadata, broken references, encoding damage and personal contact details are caught, explained and either blocked or fixed. Only content that passes the gates is published, locally or to **Azure AI Search**.

Most RAG failures in production trace back to the documents, not the model: a stale revision still in the index, two documents that disagree, a scan nobody can read. This pipeline makes those problems visible and keeps them out of the answers.

![documents](docs/images/documents.png)

## What a run does

```mermaid
flowchart LR
    IN[Inbox<br/>local folder or<br/>Blob container] --> REC[Reconcile<br/>added · changed · deleted · unchanged]
    REC --> EX[Extract + chunk<br/>only new/changed files<br/>OCR for scans]
    EX --> DC[Document checks]
    DC --> G1{Document gate}
    G1 -->|critical| Q[Quarantine]
    G1 --> DUP{Duplicate /<br/>superseded?}
    DUP --> CC[Corpus checks<br/>conflicts · near-duplicates]
    CC --> G2{Chunk gate}
    G2 -->|conflict| H[Hold rows]
    G2 --> R[Redact PII]
    R --> PUB[Publish<br/>chunks.jsonl / Azure AI Search<br/>withdraw stale chunks]
    PUB --> REP[Report<br/>JSON · HTML · lineage · history]
```

1. **Reconcile** the inbox with a registry of every file seen before (path + SHA-256). Unchanged files reuse cached chunks, so re-running is cheap and idempotent. Deleted files are withdrawn from the index.
2. **Extract and chunk** new or changed PDFs: text with section context, tables (whole and per row with repeated headers), vector diagrams and charts, and OCR for image-only pages.
3. **Check** every document, then the corpus as a whole.
4. **Gate**: quarantine, deduplicate, supersede, hold conflicting rows, redact personal data.
5. **Publish** what passed and **report** what did not.

## Checks

| Dimension | Check | Severity | Action |
|---|---|---|---|
| Validity | `metadata`: document id or revision missing | critical | quarantine file |
| Validity | `chunk_schema`: chunk missing required fields | critical | quarantine file |
| Validity | `chunk_length`: chunk under/over word limits | warning | report |
| Accuracy | `ocr_confidence`: page OCR confidence < 60 | critical | quarantine file |
| Accuracy | `ocr_confidence`: page OCR confidence < 80 | warning | report |
| Accuracy | `doc_id_mismatch`: file name and content disagree (OCR misread, mislabeled file) | warning | report |
| Accuracy | `conflicting_values`: same table row and column, different value in two active documents | critical | hold those rows from every document involved |
| Uniqueness | `duplicate_document`: byte-identical files | critical | publish the canonical file once |
| Uniqueness | `near_duplicate_chunk`: ≥ 0.9 Jaccard on word 5-grams across documents | warning | publish the first only |
| Freshness | `superseded_revision`: older revision of the same document id | info | exclude from index |
| Freshness | `freshness`: effective date older than 5 years, or missing | warning | report |
| Integrity | `broken_reference`: text cites a Table/Figure the document does not contain | warning | report |
| Integrity | `empty_pages`: pages that produced no content | warning | report |
| Integrity | `encoding`: mojibake such as `â€™`, `Ã©` | warning | report |
| Compliance | `personal_data`: emails and phone numbers | warning | redact in published chunks |

Every threshold is configurable through environment variables (see `.env.example`).

## Sample document drop

`python -m ragdq.cli generate` writes ten PDFs that look like a real shared drive: three clean manuals from a fictional utility ("Contoso Energy"), plus files carrying one or more of the defects above. The expected outcome of each file is covered by the tests.

![conflicts](docs/images/conflicts.png)

## Results on the sample drop

From `python -m ragdq.cli run --as-of 2026-12-01`:

| | |
|---|---|
| Source files | 10 → 6 published, 2 quarantined, 1 duplicate, 1 superseded |
| Issues | 5 critical, 10 warning, 1 info, across 11 checks |
| Chunks | 65 published, 2 held (the conflicting 500 kVA fuse rows) |
| Second run, same inbox | 10 unchanged, 0 files re-extracted |
| Contradicting card deleted | conflict clears, the held row is published again, 5 chunks withdrawn |

OCR-derived findings on the degraded scan can vary slightly between Tesseract versions.

## Quick start

```bash
git clone https://github.com/srikanthot/rag-data-ingestion-pipeline-azure.git
cd rag-data-ingestion-pipeline-azure
python -m venv .venv && source .venv/bin/activate
pip install -e ".[azure,dev]"       # needs Tesseract: apt install tesseract-ocr / brew install tesseract

make demo                            # write the sample drop and run the pipeline
make report                          # latest report as Markdown (HTML: data/runs/latest.html)
make ui                              # dashboard on http://localhost:8501
python -m ragdq.cli run --fail-on critical   # exit code 1 if critical issues exist (use in CI)
```

Docker: `docker build -t ragdq . && docker run -p 8501:8501 ragdq`.

## Azure

* **Publish to Azure AI Search:** set `PUBLISH_TARGET=azure` and `AZURE_SEARCH_ENDPOINT` (key optional; Microsoft Entra ID is used when blank). The publisher creates the index if needed, uploads the gated chunks, and **deletes** chunks that are no longer published (deleted files, new revisions, quarantined or held content).
* **Event-driven ingestion:** `function_app.py` is an Azure Functions (Python v2) blob trigger on the `manuals-inbox` container. Each upload mirrors the container, runs the pipeline and publishes. Deploy with `func azure functionapp publish <app-name>`; app settings are listed in `ragdq/azure/function_app.py`.

## Project layout

```
ragdq/
  synth/generate_corpus.py   sample drop with realistic defects
  ingest/extract.py          text, tables, figures, OCR (grid lines removed before OCR)
  ingest/chunker.py          section-aware chunks with provenance and document manifest
  registry.py                file registry, reconciliation, chunk cache
  checks/rules.py            document, chunk and corpus checks
  gates.py                   quarantine / duplicate / superseded / hold / redact decisions and scores
  pipeline.py                one run end to end, run history
  report.py                  HTML and Markdown reports
  azure/search_publisher.py  Azure AI Search upload and stale-chunk withdrawal
  azure/function_app.py      Azure Functions blob trigger
ui/streamlit_app.py          dashboard: documents, issues, conflicts, published chunks, history, lineage
tests/                       25 tests, including incremental runs and a fake Azure Search client
```

## Design notes

See [docs/DESIGN.md](docs/DESIGN.md).

## License

MIT

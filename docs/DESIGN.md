# Design notes

## Why gate the data

A RAG system answers from whatever is in its index. If the index holds a superseded revision, a copy of a document, or two documents that disagree, retrieval will surface them and the model will repeat them with citations. Fixing this after the fact (prompting, reranking) treats the symptom. Gating at ingestion keeps the bad content out and gives the document owner a specific list of what to fix.

## Choices

| Question | Options | Chosen | Reason |
|---|---|---|---|
| Where to check | at query time; at ingestion | **ingestion**, with reports | problems are fixed once, at the source, by the owner |
| Incremental ingestion | re-process everything; diff by modified time; diff by content hash | **content hash registry** | modified times change on copy; hashes do not |
| Duplicates | filename similarity; content hash; embeddings | **hash for files, 5-gram Jaccard for chunks** | exact and cheap; no model required |
| Conflicts | LLM contradiction detection; structured comparison | **structured comparison of table rows** (row key + column) | deterministic and explainable for ratings and settings, which are what matter in manuals; an LLM pass can be added for prose |
| Severity handling | fail the run; drop silently; quarantine with reasons | **quarantine / hold with reasons**, `--fail-on` for CI | the rest of the corpus still publishes; nothing disappears without a record |
| Personal data | block; redact; ignore | **redact** emails and phone numbers | keeps the useful content; Presidio-based detection lives in the guardrails project |

## Conflict policy

When two active documents disagree on a table value, the pipeline cannot know which one is right. It holds the disagreeing rows from **both** documents and publishes everything else. Once an owner fixes or retires one document, the next run clears the conflict and publishes the correct row automatically (tested in `test_deleted_file_is_withdrawn`).

## Scores

Per file: `100 − 25 × critical − 5 × warning`, floored at 0. The score is for triage, not for gating; the gates use severities.

## Run artifacts

* `data/registry.json`: every file, hash, first seen, last ingested, manifest
* `data/work/chunk_cache/<sha256>.jsonl`: extracted chunks per file version
* `data/published/chunks.jsonl`: what the index should contain
* `data/runs/<run_id>.json`, `latest.json`, `latest.html`: decisions, issues, lineage, thresholds

## Extending

Add a function to `ragdq/checks/rules.py` that returns `Issue`s and register it in `DOC_CHECKS` (or call it from `gates.evaluate` for corpus-level checks). If it should block publishing, add its name to `DOC_BLOCKING` in `gates.py`.

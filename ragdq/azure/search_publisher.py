"""Publish gated chunks to Azure AI Search and withdraw stale ones.

Only chunks that passed the quality gates are uploaded. Chunks that belong to
deleted or changed source files, or that are no longer published (quarantined,
superseded, held), are deleted from the index so it never serves content the
gates rejected.
"""

from __future__ import annotations

import logging

from ragdq.config import Settings
from ragdq.models import Chunk
from ragdq.registry import Reconciliation

log = logging.getLogger(__name__)
SEMANTIC_CONFIG = "kb-semantic"


def _credential(s: Settings):
    if s.azure_search_api_key:
        from azure.core.credentials import AzureKeyCredential

        return AzureKeyCredential(s.azure_search_api_key)
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential()


def index_definition(name: str):
    from azure.search.documents.indexes.models import (
        SearchableField,
        SearchFieldDataType,
        SearchIndex,
        SemanticConfiguration,
        SemanticField,
        SemanticPrioritizedFields,
        SemanticSearch,
        SimpleField,
    )

    t = SearchFieldDataType
    return SearchIndex(
        name=name,
        fields=[
            SimpleField(name="chunk_id", type=t.String, key=True),
            SearchableField(name="content", type=t.String, analyzer_name="en.microsoft"),
            SearchableField(name="section", type=t.String),
            SearchableField(name="doc_title", type=t.String),
            SimpleField(name="doc_id", type=t.String, filterable=True, facetable=True),
            SimpleField(name="revision", type=t.String, filterable=True),
            SimpleField(name="page", type=t.Int32, filterable=True),
            SimpleField(name="chunk_type", type=t.String, filterable=True, facetable=True),
            SimpleField(name="source_file", type=t.String, filterable=True),
            SimpleField(name="source_sha256", type=t.String, filterable=True),
            SimpleField(name="extraction", type=t.String, filterable=True),
            SimpleField(name="is_safety_critical", type=t.Boolean, filterable=True),
        ],
        semantic_search=SemanticSearch(
            configurations=[
                SemanticConfiguration(
                    name=SEMANTIC_CONFIG,
                    prioritized_fields=SemanticPrioritizedFields(
                        title_field=SemanticField(field_name="section"),
                        content_fields=[SemanticField(field_name="content")],
                    ),
                )
            ]
        ),
    )


def to_document(c: Chunk) -> dict:
    return {
        "chunk_id": c.chunk_id.replace(".", "_"),  # keys allow letters, digits, _ - =
        "content": c.content,
        "section": c.section,
        "doc_title": c.doc_title,
        "doc_id": c.doc_id,
        "revision": c.revision,
        "page": c.page,
        "chunk_type": c.chunk_type.value,
        "source_file": c.source_file,
        "source_sha256": c.source_sha256,
        "extraction": c.extraction.value,
        "is_safety_critical": c.is_safety_critical,
    }


def stale_keys(existing_keys: set[str], published: list[Chunk]) -> set[str]:
    """Keys in the index that are not in the current published set."""
    return existing_keys - {to_document(c)["chunk_id"] for c in published}


def publish_to_azure_search(published: list[Chunk], recon: Reconciliation, s: Settings, client=None) -> int:
    if client is None:
        from azure.search.documents import SearchClient
        from azure.search.documents.indexes import SearchIndexClient

        cred = _credential(s)
        SearchIndexClient(s.azure_search_endpoint, cred).create_or_update_index(index_definition(s.azure_search_index))
        client = SearchClient(s.azure_search_endpoint, s.azure_search_index, cred)

    existing = {r["chunk_id"] for r in client.search(search_text="*", select=["chunk_id"], top=100000)}
    to_delete = stale_keys(existing, published)
    if to_delete:
        client.delete_documents([{"chunk_id": k} for k in sorted(to_delete)])
        log.info("withdrew %d stale chunks (deleted/changed files: %s)", len(to_delete), recon.deleted + recon.changed)

    docs = [to_document(c) for c in published]
    for i in range(0, len(docs), 500):
        results = client.merge_or_upload_documents(docs[i : i + 500])
        failed = [r.key for r in results if not r.succeeded]
        if failed:
            raise RuntimeError(f"{len(failed)} chunks failed to upload, e.g. {failed[:3]}")
    return len(docs)

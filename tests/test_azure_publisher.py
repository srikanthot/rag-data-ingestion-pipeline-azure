"""Azure AI Search publishing, tested against an in-memory fake client."""

import json
from types import SimpleNamespace

import pytest

pytest.importorskip("azure.search.documents")

from ragdq.azure.search_publisher import (  # noqa: E402
    index_definition,
    publish_to_azure_search,
    stale_keys,
    to_document,
)
from ragdq.models import Chunk  # noqa: E402
from ragdq.registry import Reconciliation  # noqa: E402


class FakeSearchClient:
    def __init__(self, keys):
        self.docs = {k: {"chunk_id": k} for k in keys}

    def search(self, search_text, select, top):
        return list(self.docs.values())

    def delete_documents(self, docs):
        for d in docs:
            self.docs.pop(d["chunk_id"], None)

    def merge_or_upload_documents(self, docs):
        for d in docs:
            self.docs[d["chunk_id"]] = d
        return [SimpleNamespace(key=d["chunk_id"], succeeded=True) for d in docs]


@pytest.fixture
def published(settings, report):
    return [Chunk.from_dict(json.loads(line)) for line in settings.published_path.open()]


def test_index_definition():
    idx = index_definition("kb")
    names = {f.name for f in idx.fields}
    assert {"chunk_id", "content", "source_sha256", "doc_id", "revision"} <= names


def test_stale_chunks_are_withdrawn(published, settings):
    client = FakeSearchClient({"OLD-CHUNK-1", "OLD-CHUNK-2", to_document(published[0])["chunk_id"]})
    n = publish_to_azure_search(published, Reconciliation(deleted=["old.pdf"]), settings, client=client)
    assert n == len(published)
    assert "OLD-CHUNK-1" not in client.docs and "OLD-CHUNK-2" not in client.docs
    assert set(client.docs) == {to_document(c)["chunk_id"] for c in published}


def test_stale_keys():
    assert stale_keys({"a", "b"}, []) == {"a", "b"}

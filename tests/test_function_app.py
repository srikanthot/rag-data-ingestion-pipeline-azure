"""The Azure Functions wrapper: blob container sync is tested with a fake client."""

from types import SimpleNamespace

import pytest

pytest.importorskip("azure.functions")
pytest.importorskip("azure.storage.blob")


class FakeContainer:
    def __init__(self, blobs):
        self.blobs = blobs

    def list_blobs(self):
        return [SimpleNamespace(name=n) for n in self.blobs]

    def download_blob(self, name):
        return SimpleNamespace(readall=lambda: self.blobs[name])


def test_sync_container_mirrors_blobs(tmp_path, monkeypatch):
    import azure.storage.blob as blob_mod

    from ragdq.azure import function_app

    fake = FakeContainer({"folder/a.pdf": b"%PDF-a", "b.PDF": b"%PDF-b", "notes.txt": b"x"})
    monkeypatch.setattr(blob_mod.ContainerClient, "from_connection_string", staticmethod(lambda *a, **k: fake))
    (tmp_path / "old.pdf").write_bytes(b"%PDF-old")

    n = function_app.sync_container("conn", "manuals-inbox", tmp_path)

    assert n == 2
    assert sorted(p.name for p in tmp_path.glob("*")) == ["a.pdf", "b.PDF"]
    assert (tmp_path / "a.pdf").read_bytes() == b"%PDF-a"

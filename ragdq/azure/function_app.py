"""Azure Functions entry point (Python v2 programming model).

A PDF landing in the `manuals-inbox` blob container triggers a pipeline run.
The function syncs the container to local scratch storage, runs the same
pipeline as the CLI and publishes to Azure AI Search.

Deploy the repository root with `func azure functionapp publish <app>`; the
`function_app.py` at the root re-exports `app` from this module.
App settings: AzureWebJobsStorage, AZURE_STORAGE_CONNECTION_STRING,
AZURE_SEARCH_ENDPOINT (+ key or managed identity), PUBLISH_TARGET=azure.
"""

from __future__ import annotations

import logging
import os
from dataclasses import replace
from pathlib import Path

import azure.functions as func

from ragdq.config import get_settings
from ragdq.pipeline import run

app = func.FunctionApp()
SCRATCH = Path(os.getenv("DQ_SCRATCH_DIR", "/tmp/ragdq"))


def sync_container(connection_string: str, container: str, inbox: Path) -> int:
    """Mirror the blob container into the local inbox (adds, updates and deletes)."""
    from azure.storage.blob import ContainerClient

    inbox.mkdir(parents=True, exist_ok=True)
    cc = ContainerClient.from_connection_string(connection_string, container)
    names = set()
    for blob in cc.list_blobs():
        if not blob.name.lower().endswith(".pdf"):
            continue
        name = Path(blob.name).name
        names.add(name)
        (inbox / name).write_bytes(cc.download_blob(blob.name).readall())
    for stale in inbox.iterdir():
        if stale.suffix.lower() == ".pdf" and stale.name not in names:
            stale.unlink()
    return len(names)


@app.blob_trigger(arg_name="blob", path="manuals-inbox/{name}", connection="AzureWebJobsStorage")
def on_manual_uploaded(blob: func.InputStream) -> None:
    s = replace(get_settings(), data_dir=SCRATCH, publish_target="azure")
    n = sync_container(s.azure_storage_connection, s.azure_storage_container, s.inbox)
    report = run(s)
    summary = report["summary"]
    logging.info(
        "ragdq run %s triggered by %s: %d files, %s, %d chunks published, %d critical issues",
        report["run_id"],
        blob.name,
        n,
        summary["by_status"],
        summary["published_chunks"],
        summary["issues"]["critical"],
    )

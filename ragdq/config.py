"""Pipeline settings and quality thresholds (environment variables override)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # optional
    pass


def _env(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Thresholds:
    min_ocr_confidence: float = field(
        default_factory=lambda: float(_env("DQ_MIN_OCR_CONFIDENCE", "60"))
    )  # below = critical
    warn_ocr_confidence: float = field(
        default_factory=lambda: float(_env("DQ_WARN_OCR_CONFIDENCE", "80"))
    )  # below = warning
    max_age_years: float = field(
        default_factory=lambda: float(_env("DQ_MAX_AGE_YEARS", "5"))
    )  # older effective date = stale
    min_chunk_words: int = field(default_factory=lambda: int(_env("DQ_MIN_CHUNK_WORDS", "3")))
    max_chunk_words: int = field(default_factory=lambda: int(_env("DQ_MAX_CHUNK_WORDS", "400")))
    near_duplicate_jaccard: float = field(default_factory=lambda: float(_env("DQ_NEAR_DUP_JACCARD", "0.9")))


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "data")))
    # "local" writes data/published/chunks.jsonl, "azure" also uploads to Azure AI Search
    publish_target: str = field(default_factory=lambda: _env("PUBLISH_TARGET", "local"))
    ocr_dpi: int = field(default_factory=lambda: int(_env("OCR_DPI", "300")))
    redact_pii: bool = field(default_factory=lambda: _env("DQ_REDACT_PII", "true").lower() == "true")
    thresholds: Thresholds = field(default_factory=Thresholds)

    azure_search_endpoint: str = field(default_factory=lambda: _env("AZURE_SEARCH_ENDPOINT", ""))
    azure_search_api_key: str = field(default_factory=lambda: _env("AZURE_SEARCH_API_KEY", ""))
    azure_search_index: str = field(default_factory=lambda: _env("AZURE_SEARCH_INDEX", "technical-manuals"))
    azure_storage_connection: str = field(default_factory=lambda: _env("AZURE_STORAGE_CONNECTION_STRING", ""))
    azure_storage_container: str = field(default_factory=lambda: _env("AZURE_STORAGE_CONTAINER", "manuals-inbox"))

    @property
    def inbox(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def work(self) -> Path:
        return self.data_dir / "work"

    @property
    def figures_dir(self) -> Path:
        return self.work / "figures"

    @property
    def registry_path(self) -> Path:
        return self.data_dir / "registry.json"

    @property
    def published_path(self) -> Path:
        return self.data_dir / "published" / "chunks.jsonl"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"


def get_settings() -> Settings:
    return Settings()

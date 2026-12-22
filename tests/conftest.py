from __future__ import annotations

import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from ragdq.config import Settings
from ragdq.pipeline import run
from ragdq.synth.generate_corpus import generate_corpus

AS_OF = date(2026, 12, 1)


@pytest.fixture(scope="session")
def corpus_dir(tmp_path_factory) -> Path:
    """Sample document drop, generated once and copied per test that mutates it."""
    d = tmp_path_factory.mktemp("corpus")
    generate_corpus(d)
    return d


@pytest.fixture(scope="session")
def settings(tmp_path_factory, corpus_dir) -> Settings:
    data = tmp_path_factory.mktemp("data")
    shutil.copytree(corpus_dir, data / "inbox")
    return replace(Settings(), data_dir=data, publish_target="local")


@pytest.fixture(scope="session")
def report(settings) -> dict:
    return run(settings, AS_OF)


@pytest.fixture
def fresh_settings(tmp_path, corpus_dir) -> Settings:
    shutil.copytree(corpus_dir, tmp_path / "inbox")
    return replace(Settings(), data_dir=tmp_path, publish_target="local")


def issues_of(report: dict, check: str) -> list[dict]:
    return [i for i in report["issues"] if i["check"] == check]

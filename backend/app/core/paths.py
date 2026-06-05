from __future__ import annotations

from pathlib import Path

from app.settings import settings


def data_dir() -> Path:
    return Path(settings.data_dir).resolve()


def artifacts_dir() -> Path:
    return Path(settings.artifacts_dir).resolve()


def duckdb_path() -> Path:
    return Path(settings.duckdb_path).resolve()


from __future__ import annotations

from pydantic import BaseModel


class Settings(BaseModel):
    project_name: str = "StormSage API"
    data_dir: str = "data"
    artifacts_dir: str = "artifacts"
    duckdb_path: str = "artifacts/stormsage.duckdb"


settings = Settings()


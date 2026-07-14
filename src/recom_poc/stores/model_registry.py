"""SQLite-backed model registry (plan §1: stands in for MLflow Registry).

The registry is the single handoff point between TRAIN and SERVE (plan §0 SERVE<->TRAIN
contract): training registers a version, the gate decides staged vs blocked, promotion moves
a version to `production`, and the serving model_server reads only the `production` pointer.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from recom_poc.dsl import ModelSchema

STAGE_STAGED = "staged"
STAGE_PRODUCTION = "production"
STAGE_BLOCKED = "blocked"
STAGE_ARCHIVED = "archived"


class RegistryEntry(BaseModel):
    id: int
    model_name: str
    version: int
    stage: str
    metrics: dict[str, float]
    artifact_path: str
    signature: ModelSchema
    created_at: str


class ModelRegistry:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS model_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                model_name TEXT NOT NULL,
                version INTEGER NOT NULL,
                stage TEXT NOT NULL,
                metrics TEXT NOT NULL,
                artifact_path TEXT NOT NULL,
                signature TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(model_name, version)
            )
            """
        )
        self._conn.commit()

    def _next_version(self, model_name: str) -> int:
        row = self._conn.execute(
            "SELECT MAX(version) FROM model_versions WHERE model_name = ?", (model_name,)
        ).fetchone()
        return (row[0] or 0) + 1

    def register(
        self,
        model_name: str,
        metrics: dict[str, float],
        artifact_path: str,
        signature: ModelSchema,
        stage: str = STAGE_STAGED,
    ) -> RegistryEntry:
        version = self._next_version(model_name)
        created_at = datetime.now(UTC).isoformat()
        cur = self._conn.execute(
            """
            INSERT INTO model_versions
                (model_name, version, stage, metrics, artifact_path, signature, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                model_name,
                version,
                stage,
                json.dumps(metrics),
                artifact_path,
                signature.model_dump_json(),
                created_at,
            ),
        )
        self._conn.commit()
        return RegistryEntry(
            id=cur.lastrowid,
            model_name=model_name,
            version=version,
            stage=stage,
            metrics=metrics,
            artifact_path=artifact_path,
            signature=signature,
            created_at=created_at,
        )

    def promote(self, model_name: str, version: int, stage: str = STAGE_PRODUCTION) -> None:
        if stage == STAGE_PRODUCTION:
            self._conn.execute(
                "UPDATE model_versions SET stage = ? WHERE model_name = ? AND stage = ?",
                (STAGE_ARCHIVED, model_name, STAGE_PRODUCTION),
            )
        self._conn.execute(
            "UPDATE model_versions SET stage = ? WHERE model_name = ? AND version = ?",
            (stage, model_name, version),
        )
        self._conn.commit()

    def _row_to_entry(self, row: tuple) -> RegistryEntry:
        (id_, model_name, version, stage, metrics, artifact_path, signature, created_at) = row
        return RegistryEntry(
            id=id_,
            model_name=model_name,
            version=version,
            stage=stage,
            metrics=json.loads(metrics),
            artifact_path=artifact_path,
            signature=ModelSchema.model_validate_json(signature),
            created_at=created_at,
        )

    def get_production(self, model_name: str) -> RegistryEntry | None:
        row = self._conn.execute(
            "SELECT * FROM model_versions WHERE model_name = ? AND stage = ? "
            "ORDER BY version DESC LIMIT 1",
            (model_name, STAGE_PRODUCTION),
        ).fetchone()
        return self._row_to_entry(row) if row else None

    def get_version(self, model_name: str, version: int) -> RegistryEntry | None:
        row = self._conn.execute(
            "SELECT * FROM model_versions WHERE model_name = ? AND version = ?",
            (model_name, version),
        ).fetchone()
        return self._row_to_entry(row) if row else None

    def list_versions(self, model_name: str) -> list[RegistryEntry]:
        rows = self._conn.execute(
            "SELECT * FROM model_versions WHERE model_name = ? ORDER BY version DESC",
            (model_name,),
        ).fetchall()
        return [self._row_to_entry(r) for r in rows]

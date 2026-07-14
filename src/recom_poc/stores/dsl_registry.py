"""SQLite-backed version history + rollback for the two DSL layers.

Mirrors stores/model_registry.py's versioning pattern (the user explicitly asked for this
parity: "두 개의 파일도 롤백될 수 있도록 버전관리가 되어야해" -- the two DSL files should also
be version-managed like models already are). Every publish creates a new, immutable version
row; exactly one version per layer is "active" (analogous to ModelRegistry's `production`
stage); rollback reactivates an older version in place rather than deleting history.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

LAYER_PIPELINE = "pipeline"
LAYER_SCHEMA = "schema"


class DslVersionEntry(BaseModel):
    id: int
    layer: str
    version: int
    content: str  # raw JSON of the PipelineConfig/SchemaConfig
    created_at: str
    is_active: bool


class DslConfigRegistry:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dsl_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                layer TEXT NOT NULL,
                version INTEGER NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 0,
                UNIQUE(layer, version)
            )
            """
        )
        self._conn.commit()

    def _next_version(self, layer: str) -> int:
        row = self._conn.execute(
            "SELECT MAX(version) FROM dsl_versions WHERE layer = ?", (layer,)
        ).fetchone()
        return (row[0] or 0) + 1

    def register_version(self, layer: str, content_json: str) -> DslVersionEntry:
        """Record a new, immutable version and make it the active one."""
        version = self._next_version(layer)
        created_at = datetime.now(UTC).isoformat()
        self._conn.execute("UPDATE dsl_versions SET is_active = 0 WHERE layer = ?", (layer,))
        cur = self._conn.execute(
            """
            INSERT INTO dsl_versions (layer, version, content, created_at, is_active)
            VALUES (?, ?, ?, ?, 1)
            """,
            (layer, version, content_json, created_at),
        )
        self._conn.commit()
        return DslVersionEntry(
            id=cur.lastrowid,
            layer=layer,
            version=version,
            content=content_json,
            created_at=created_at,
            is_active=True,
        )

    def _row_to_entry(self, row: tuple) -> DslVersionEntry:
        id_, layer, version, content, created_at, is_active = row
        return DslVersionEntry(
            id=id_,
            layer=layer,
            version=version,
            content=content,
            created_at=created_at,
            is_active=bool(is_active),
        )

    def get_active_version(self, layer: str) -> DslVersionEntry | None:
        row = self._conn.execute(
            "SELECT * FROM dsl_versions WHERE layer = ? AND is_active = 1", (layer,)
        ).fetchone()
        return self._row_to_entry(row) if row else None

    def get_version(self, layer: str, version: int) -> DslVersionEntry | None:
        row = self._conn.execute(
            "SELECT * FROM dsl_versions WHERE layer = ? AND version = ?", (layer, version)
        ).fetchone()
        return self._row_to_entry(row) if row else None

    def list_versions(self, layer: str) -> list[DslVersionEntry]:
        rows = self._conn.execute(
            "SELECT * FROM dsl_versions WHERE layer = ? ORDER BY version DESC", (layer,)
        ).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def rollback(self, layer: str, version: int) -> DslVersionEntry:
        """Reactivate an existing version in place -- does not create a new row or touch
        the content of any other version, so history stays a complete, untouched record."""
        target = self.get_version(layer, version)
        if target is None:
            raise ValueError(f"no such {layer} DSL version: {version}")
        self._conn.execute("UPDATE dsl_versions SET is_active = 0 WHERE layer = ?", (layer,))
        self._conn.execute(
            "UPDATE dsl_versions SET is_active = 1 WHERE layer = ? AND version = ?",
            (layer, version),
        )
        self._conn.commit()
        active = self.get_version(layer, version)
        assert active is not None
        return active

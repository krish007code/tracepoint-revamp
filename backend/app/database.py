from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS documents (
 id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL,
 source_type TEXT NOT NULL CHECK(source_type IN ('fir','cdr','financial','surveillance','social','other')),
 raw_text TEXT NOT NULL, stored_path TEXT, structured_path TEXT, structured_json TEXT,
 analysis_json TEXT, content_sha256 TEXT, uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 processing_status TEXT NOT NULL DEFAULT 'pending' CHECK(processing_status IN ('pending','processing','done','failed')),
 error_message TEXT
);
CREATE TABLE IF NOT EXISTS entities (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 type TEXT NOT NULL CHECK(type IN ('person','phone','vehicle','location','organization')),
 value TEXT NOT NULL, normalized_value TEXT NOT NULL,
 first_seen_doc_id INTEGER NOT NULL REFERENCES documents(id), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_exact ON entities(type, normalized_value);
CREATE TABLE IF NOT EXISTS entity_mentions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 context TEXT NOT NULL DEFAULT '', confidence REAL CHECK(confidence BETWEEN 0 AND 1),
 UNIQUE(entity_id, document_id)
);
CREATE TABLE IF NOT EXISTS relationships (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entity_a_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 entity_b_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 relationship_type TEXT NOT NULL, source_doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 confidence REAL CHECK(confidence BETWEEN 0 AND 1), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(entity_a_id < entity_b_id), UNIQUE(entity_a_id, entity_b_id, relationship_type, source_doc_id)
);
CREATE TABLE IF NOT EXISTS queries (
 id INTEGER PRIMARY KEY AUTOINCREMENT, query_text TEXT NOT NULL, result_summary TEXT NOT NULL,
 matched_entity_ids TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS audit_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, aggregate_type TEXT NOT NULL,
 aggregate_id TEXT NOT NULL, payload_json TEXT NOT NULL, previous_hash TEXT,
 event_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(documents)")}
            for name, kind in {
                "structured_path": "TEXT", "structured_json": "TEXT",
                "analysis_json": "TEXT", "content_sha256": "TEXT",
            }.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE documents ADD COLUMN {name} {kind}")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_mentions_document ON entity_mentions(document_id)")
            connection.execute("CREATE INDEX IF NOT EXISTS idx_relationships_source ON relationships(source_doc_id)")
            connection.execute("PRAGMA optimize")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

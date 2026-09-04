from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


ENTITY_TYPES = ("person", "phone", "vehicle", "organization", "location", "account", "transaction", "device", "imei", "imsi", "email", "social_handle", "ip_address", "case", "event", "date_time")
REVIEW_STATES = ("unreviewed", "confirmed", "rejected", "uncertain")

SCHEMA = f"""
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS documents (
 id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, source_type TEXT NOT NULL,
 raw_text TEXT NOT NULL, stored_path TEXT, structured_path TEXT, structured_json TEXT,
 analysis_json TEXT, content_sha256 TEXT, uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 processing_status TEXT NOT NULL DEFAULT 'pending', error_message TEXT,
 extraction_version TEXT, model_name TEXT, model_version TEXT
);
CREATE TABLE IF NOT EXISTS entities (
 id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL CHECK(type IN {ENTITY_TYPES}),
 value TEXT NOT NULL, canonical_value TEXT NOT NULL, normalized_value TEXT NOT NULL,
 first_seen_doc_id INTEGER NOT NULL REFERENCES documents(id), resolution_confidence REAL NOT NULL DEFAULT 1 CHECK(resolution_confidence BETWEEN 0 AND 1),
 review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS entity_mentions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, chunk_id TEXT NOT NULL,
 raw_value TEXT NOT NULL, context TEXT NOT NULL DEFAULT '', start_offset INTEGER NOT NULL,
 end_offset INTEGER NOT NULL, confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
 extraction_method TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(end_offset >= start_offset), UNIQUE(document_id,chunk_id,start_offset,end_offset,entity_id)
);
CREATE TABLE IF NOT EXISTS entity_aliases (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 alias TEXT NOT NULL, normalized_alias TEXT NOT NULL, source_document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL,
 confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1), review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}),
 UNIQUE(entity_id,normalized_alias,source_document_id)
);
CREATE TABLE IF NOT EXISTS relations (
 id INTEGER PRIMARY KEY AUTOINCREMENT, subject_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 predicate TEXT NOT NULL, object_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1), extraction_confidence REAL NOT NULL,
 entity_resolution_confidence REAL NOT NULL, evidence_grounding_confidence REAL NOT NULL,
 source_reliability_factor REAL NOT NULL, confidence_components_json TEXT NOT NULL,
 extraction_method TEXT NOT NULL, review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}),
 information_status TEXT NOT NULL DEFAULT 'observed' CHECK(information_status IN ('observed','inferred','predicted','rejected','reviewed')),
 negated INTEGER NOT NULL DEFAULT 0, hypothetical INTEGER NOT NULL DEFAULT 0, alleged INTEGER NOT NULL DEFAULT 0,
 valid_from TEXT, valid_to TEXT, event_time TEXT, model_name TEXT, model_version TEXT, prompt_version TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 legacy_relationship_id INTEGER UNIQUE
);
CREATE TABLE IF NOT EXISTS relation_evidence (
 id INTEGER PRIMARY KEY AUTOINCREMENT, relation_id INTEGER NOT NULL REFERENCES relations(id) ON DELETE CASCADE,
 document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, chunk_id TEXT NOT NULL,
 evidence_text TEXT NOT NULL, start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL,
 evidence_confidence REAL NOT NULL CHECK(evidence_confidence BETWEEN 0 AND 1),
 UNIQUE(relation_id,document_id,chunk_id,start_offset,end_offset)
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, event_time TEXT, end_time TEXT,
 location_entity_id INTEGER REFERENCES entities(id) ON DELETE SET NULL, amount REAL, currency TEXT,
 description TEXT NOT NULL DEFAULT '', confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1),
 review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}),
 extraction_method TEXT NOT NULL DEFAULT 'unknown', source_document_id INTEGER REFERENCES documents(id) ON DELETE CASCADE,
 chunk_id TEXT, model_name TEXT, model_version TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS event_participants (
 event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 role TEXT NOT NULL, confidence REAL NOT NULL CHECK(confidence BETWEEN 0 AND 1), PRIMARY KEY(event_id,entity_id,role)
);
CREATE TABLE IF NOT EXISTS event_evidence (
 id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
 document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE, chunk_id TEXT NOT NULL,
 evidence_text TEXT NOT NULL, start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL, confidence REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS entity_merge_candidates (
 id INTEGER PRIMARY KEY AUTOINCREMENT, entity_a_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 entity_b_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE, match_score REAL NOT NULL,
 matching_features_json TEXT NOT NULL, recommendation TEXT NOT NULL CHECK(recommendation IN ('SAME_ENTITY','DIFFERENT_ENTITY','UNCERTAIN')),
 review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}), reviewed_at TEXT,
 UNIQUE(entity_a_id,entity_b_id)
);
CREATE TABLE IF NOT EXISTS entity_merge_decisions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, candidate_id INTEGER NOT NULL, entity_a_id INTEGER NOT NULL, entity_b_id INTEGER NOT NULL,
 entity_type TEXT NOT NULL, entity_a_value TEXT NOT NULL, entity_b_value TEXT NOT NULL, match_score REAL NOT NULL,
 matching_features_json TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision IN ('SAME_ENTITY','DIFFERENT_ENTITY')),
 document_a_id INTEGER, document_b_id INTEGER, reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(candidate_id)
);
CREATE TABLE IF NOT EXISTS alerts (
 id INTEGER PRIMARY KEY AUTOINCREMENT, alert_type TEXT NOT NULL, severity TEXT NOT NULL,
 score REAL NOT NULL, title TEXT NOT NULL, explanation TEXT NOT NULL, supporting_features_json TEXT NOT NULL,
 review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}), confidence REAL NOT NULL DEFAULT 0,
 time_window_start TEXT, time_window_end TEXT, model_name TEXT, model_version TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS alert_entities (alert_id INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE, entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE, PRIMARY KEY(alert_id,entity_id));
CREATE TABLE IF NOT EXISTS alert_events (alert_id INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE, event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, PRIMARY KEY(alert_id,event_id));
CREATE TABLE IF NOT EXISTS predicted_relations (
 id INTEGER PRIMARY KEY AUTOINCREMENT, subject_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 predicate TEXT NOT NULL, object_entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
 confidence REAL NOT NULL, model_name TEXT NOT NULL, model_version TEXT NOT NULL, features_json TEXT NOT NULL,
 review_status TEXT NOT NULL DEFAULT 'unreviewed' CHECK(review_status IN {REVIEW_STATES}), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS model_runs (
 id INTEGER PRIMARY KEY AUTOINCREMENT, run_type TEXT NOT NULL, model_name TEXT NOT NULL, model_version TEXT NOT NULL,
 metadata_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS queries (id INTEGER PRIMARY KEY AUTOINCREMENT, query_text TEXT NOT NULL, result_summary TEXT NOT NULL, matched_entity_ids TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, event_type TEXT NOT NULL, aggregate_type TEXT NOT NULL, aggregate_id TEXT NOT NULL, payload_json TEXT NOT NULL, previous_hash TEXT, event_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS idx_entities_type_normalized ON entities(type,normalized_value);
CREATE INDEX IF NOT EXISTS idx_mentions_entity ON entity_mentions(entity_id);
CREATE INDEX IF NOT EXISTS idx_mentions_entity_document ON entity_mentions(entity_id,document_id);
CREATE INDEX IF NOT EXISTS idx_mentions_document_chunk ON entity_mentions(document_id,chunk_id);
CREATE INDEX IF NOT EXISTS idx_relations_subject ON relations(subject_entity_id,predicate);
CREATE INDEX IF NOT EXISTS idx_relations_object ON relations(object_entity_id,predicate);
CREATE INDEX IF NOT EXISTS idx_relations_lookup ON relations(subject_entity_id,predicate,object_entity_id,negated,hypothetical,event_time);
CREATE INDEX IF NOT EXISTS idx_relation_evidence_document ON relation_evidence(document_id,chunk_id);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(event_time);
CREATE INDEX IF NOT EXISTS idx_alerts_review ON alerts(review_status,severity);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path

    @staticmethod
    def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=OFF")
            if self._columns(connection, "documents"):
                for name, kind in {
                    "structured_path": "TEXT", "structured_json": "TEXT", "analysis_json": "TEXT", "content_sha256": "TEXT",
                    "extraction_version": "TEXT", "model_name": "TEXT", "model_version": "TEXT",
                }.items():
                    if name not in self._columns(connection, "documents"):
                        connection.execute(f"ALTER TABLE documents ADD COLUMN {name} {kind}")
            if self._columns(connection, "entities") and "canonical_value" not in self._columns(connection, "entities"):
                self._upgrade_legacy_graph(connection)
            connection.executescript(SCHEMA)
            self._migrate_legacy_relationships(connection)
            connection.execute("INSERT OR IGNORE INTO schema_migrations(version,description) VALUES (2,'evidence graph schema')")
            connection.execute("PRAGMA user_version=2")
            connection.commit()
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA optimize")
        finally:
            connection.close()

    def _upgrade_legacy_graph(self, connection: sqlite3.Connection) -> None:
        if self._columns(connection, "relationships"):
            connection.execute("ALTER TABLE relationships RENAME TO legacy_relationships")
        connection.execute("ALTER TABLE entity_mentions RENAME TO legacy_entity_mentions")
        connection.execute("ALTER TABLE entities RENAME TO legacy_entities")
        connection.executescript(SCHEMA)
        connection.execute("""INSERT INTO entities(id,type,value,canonical_value,normalized_value,first_seen_doc_id,resolution_confidence,review_status,created_at,updated_at)
            SELECT id,type,value,value,normalized_value,first_seen_doc_id,1,'unreviewed',created_at,created_at FROM legacy_entities""")
        connection.execute("""INSERT OR IGNORE INTO entity_mentions(entity_id,document_id,chunk_id,raw_value,context,start_offset,end_offset,confidence,extraction_method,created_at)
            SELECT m.entity_id,m.document_id,'legacy-document',e.value,m.context,0,LENGTH(e.value),COALESCE(m.confidence,.5),'legacy_entity_extraction',CURRENT_TIMESTAMP
            FROM legacy_entity_mentions m JOIN legacy_entities e ON e.id=m.entity_id""")
        connection.execute("DROP TABLE legacy_entity_mentions")
        connection.execute("DROP TABLE legacy_entities")

    def _migrate_legacy_relationships(self, connection: sqlite3.Connection) -> None:
        if not self._columns(connection, "legacy_relationships"):
            return
        rows = connection.execute("SELECT * FROM legacy_relationships").fetchall()
        for row in rows:
            confidence = float(row["confidence"] or .3)
            components = '{"extraction_confidence":0.4,"entity_resolution_confidence":1.0,"evidence_grounding_confidence":0.5,"source_reliability_factor":0.75}'
            cursor = connection.execute("""INSERT OR IGNORE INTO relations(subject_entity_id,predicate,object_entity_id,confidence,
                extraction_confidence,entity_resolution_confidence,evidence_grounding_confidence,source_reliability_factor,
                confidence_components_json,extraction_method,review_status,information_status,legacy_relationship_id)
                VALUES (?,?,?,'%.6f',.4,1,.5,.75,?,'legacy_chunk_co_mention','unreviewed','observed',?)""" % min(confidence, .15),
                (row["entity_a_id"], "mentioned_with", row["entity_b_id"], components, row["id"]))
            relation = connection.execute("SELECT id FROM relations WHERE legacy_relationship_id=?", (row["id"],)).fetchone()
            if relation:
                contexts = connection.execute("SELECT context FROM entity_mentions WHERE document_id=? AND entity_id IN (?,?)", (row["source_doc_id"], row["entity_a_id"], row["entity_b_id"])).fetchall()
                evidence = " | ".join(dict.fromkeys(r["context"] for r in contexts if r["context"])) or "Legacy chunk co-mention; exact passage unavailable."
                connection.execute("INSERT OR IGNORE INTO relation_evidence(relation_id,document_id,chunk_id,evidence_text,start_offset,end_offset,evidence_confidence) VALUES (?,?, 'legacy-document', ?,0,?,.5)", (relation["id"], row["source_doc_id"], evidence, len(evidence)))
        connection.execute("DROP TABLE legacy_relationships")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

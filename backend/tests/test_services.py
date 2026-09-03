from pathlib import Path

from app.audit import AuditLedger
from app.database import Database
from app.services import DocumentProcessor, build_graph, normalize, run_query


class FakeExtractor:
    def extract_entities(self, text: str, source_type: str):
        return [
            {"type": "person", "value": "Raj Kumar", "context": "Raj Kumar called", "confidence": .98},
            {"type": "phone", "value": "9876-543-210", "context": "called 9876-543-210", "confidence": .99},
            {"type": "location", "value": "New Delhi", "context": "from New Delhi", "confidence": .94},
        ]


class ChunkAwareExtractor:
    def extract_entities(self, text: str, source_type: str):
        return [
            {"type": "person", "value": "Asha Rao", "context": "Asha with Acme", "confidence": .9, "_chunk_id": "one"},
            {"type": "organization", "value": "Acme Ltd", "context": "Asha with Acme", "confidence": .9, "_chunk_id": "one"},
            {"type": "vehicle", "value": "DL01AB1234", "context": "vehicle elsewhere", "confidence": .9, "_chunk_id": "two"},
        ]


def test_processing_builds_queryable_graph(tmp_path: Path):
    database = Database(tmp_path / "tracepoint.db")
    database.initialize()
    with database.connect() as connection:
        cursor = connection.execute(
            "INSERT INTO documents(filename,source_type,raw_text) VALUES ('case.fir','fir','test')"
        )
        document_id = cursor.lastrowid
        count = DocumentProcessor(FakeExtractor(), AuditLedger()).process(
            connection, document_id, "test", "fir"
        )
    assert count == 3
    with database.connect() as connection:
        graph = build_graph(connection)
        summary, ids = run_query(connection, "Who is Raj?")
        status = connection.execute("SELECT processing_status FROM documents").fetchone()[0]
    assert status == "done"
    assert len(graph["nodes"]) == 3
    assert len(graph["edges"]) == 3
    assert ids and "Raj Kumar" in summary


def test_normalization_is_stable():
    assert normalize("phone", "+91 9876-543-210") == "9876543210"
    assert normalize("vehicle", "dl 01 ab 1234") == "DL01AB1234"
    assert normalize("person", "Raj Kumar") == "rajkumar"


def test_mapping_only_links_entities_from_same_evidence_chunk(tmp_path: Path):
    database = Database(tmp_path / "chunk-map.db")
    database.initialize()
    with database.connect() as connection:
        document_id = connection.execute(
            "INSERT INTO documents(filename,source_type,raw_text) VALUES ('case.fir','fir','test')"
        ).lastrowid
        DocumentProcessor(ChunkAwareExtractor(), AuditLedger()).process(connection, document_id, "test", "fir")
        edges = connection.execute("SELECT relationship_type FROM relationships").fetchall()
    assert [row["relationship_type"] for row in edges] == ["person_organization_link"]

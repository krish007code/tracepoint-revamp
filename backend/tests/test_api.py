from pathlib import Path

from fastapi.testclient import TestClient

from app import main
from app.audit import AuditLedger
from app.config import Settings
from app.database import Database
from app.services import DocumentProcessor


class FakeExtractor:
    def extract_entities(self, text: str, source_type: str):
        return [
            {"type": "person", "value": "Meera Shah", "context": text, "confidence": .98},
            {"type": "organization", "value": "Northstar Traders", "context": text, "confidence": .95},
        ]

    def extract_canonical(self, document):
        assert document["schema_version"] == "tracepoint.document.v1"
        return self.extract_entities(document["chunks"][0]["text"], document["source_type"])


def test_upload_graph_detail_and_query(tmp_path: Path, monkeypatch):
    settings = Settings(
        db_path=tmp_path / "api.db", upload_dir=tmp_path / "uploads",
        ollama_url="http://127.0.0.1:11434", ollama_model="test",
        llm_timeout=1, debug_llm=False,
    )
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "database", Database(settings.db_path))
    monkeypatch.setattr(main, "processor", DocumentProcessor(FakeExtractor(), AuditLedger()))
    with TestClient(main.app) as client:
        uploaded = client.post(
            "/files", data={"source_type": "financial"},
            files={"file": ("transactions.csv", b"Meera Shah,Northstar Traders", "text/csv")},
        )
        assert uploaded.status_code == 202
        assert uploaded.json()["processing_status"] == "pending"
        assert uploaded.json()["structured_ready"] == 1
        structured = client.get(f"/files/{uploaded.json()['id']}/structured").json()
        assert structured["schema_version"] == "tracepoint.document.v1"
        assert structured["chunks"] and structured["content_sha256"]
        analysis = client.get(f"/files/{uploaded.json()['id']}/analysis").json()
        assert analysis["schema_version"] == "tracepoint.analysis.v1"
        assert analysis["overview"]["entity_count"] == 2
        graph = client.get("/graph").json()
        assert len(graph["nodes"]) == 2 and len(graph["edges"]) == 1
        assert graph["edges"][0]["relationship_type"] == "person_organization_link"
        detail = client.get(f"/entities/{graph['nodes'][0]['id']}").json()
        assert detail["connection_count"] == 1 and detail["sources"]
        result = client.post("/query", json={"query_text": "Meera"})
        assert result.status_code == 201 and result.json()["matched_entity_ids"]
        assert len(client.get("/history").json()) == 1
        removed = client.delete(f"/files/{uploaded.json()['id']}")
        assert removed.status_code == 200 and removed.json()["deleted"]
        assert client.get("/files").json() == []
        assert client.get("/graph").json() == {"nodes": [], "edges": []}
        assert list(settings.upload_dir.iterdir()) == []

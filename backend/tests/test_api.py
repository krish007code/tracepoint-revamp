from pathlib import Path
import json

from fastapi.testclient import TestClient

from app import main
from app.audit import AuditLedger
from app.config import Settings
from app.database import Database
from app.services import DocumentProcessor
from app.domain import ExtractionBundle, ExtractedMention, ExtractedRelation
from app.extraction import HybridExtractor
from app.workspace_cache import workspace_cache


class FakeExtractor:
    def extract_entities(self, text: str, source_type: str):
        return [
            {"type": "person", "value": "Meera Shah", "context": text, "confidence": .98},
            {"type": "organization", "value": "Northstar Traders", "context": text, "confidence": .95},
        ]

    def extract_canonical(self, document):
        assert document["schema_version"] == "tracepoint.document.v2"
        text=document["chunks"][0]["text"]
        return ExtractionBundle(entities=[
            ExtractedMention(local_id="meera",type="person",value="Meera Shah",context=text,start_offset=0,end_offset=10,confidence=.98,extraction_method="fake",chunk_id=document["chunks"][0]["id"]),
            ExtractedMention(local_id="northstar",type="organization",value="Northstar Traders",context=text,start_offset=11,end_offset=28,confidence=.95,extraction_method="fake",chunk_id=document["chunks"][0]["id"]),
        ],relations=[ExtractedRelation(subject_local_id="meera",predicate="associated_with",object_local_id="northstar",evidence_text=text,start_offset=0,end_offset=len(text),confidence=.9,extraction_method="fake",chunk_id=document["chunks"][0]["id"])],extractor_name="fake",extractor_version="1")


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
        assert structured["schema_version"] == "tracepoint.document.v2"
        assert structured["chunks"] and structured["content_sha256"]
        analysis = client.get(f"/files/{uploaded.json()['id']}/analysis").json()
        assert analysis["schema_version"] == "tracepoint.analysis.v2"
        assert analysis["overview"]["entity_count"] == 2
        page=client.get("/files?limit=1&offset=0").json()
        assert page["total"]==1 and page["limit"]==1 and page["offset"]==0
        assert len(page["items"])==1 and page["items"][0]["entity_count"]==2 and page["items"][0]["relationship_count"]==1
        graph = client.get("/graph").json()
        assert len(graph["nodes"]) == 2 and len(graph["edges"]) == 1
        assert graph["edges"][0]["predicate"] == "associated_with"
        relation_id=graph["edges"][0]["relation_id"]
        relation=client.get(f"/relations/{relation_id}").json()
        assert relation["evidence"][0]["evidence_text"] == "Meera Shah,Northstar Traders"
        reviewed=client.patch(f"/relations/{relation_id}/review",json={"review_status":"confirmed","reviewer_role":"investigator"})
        assert reviewed.status_code == 200
        detail = client.get(f"/entities/{graph['nodes'][0]['id']}").json()
        assert detail["connection_count"] == 1 and detail["sources"]
        result = client.post("/query", json={"query_text": "Meera"})
        assert result.status_code == 201 and result.json()["matched_entity_ids"]
        assert len(client.get("/history").json()) == 1
        removed = client.delete(f"/files/{uploaded.json()['id']}")
        assert removed.status_code == 200 and removed.json()["deleted"]
        empty_page=client.get("/files").json()
        assert empty_page["items"] == [] and empty_page["total"] == 0
        empty_graph=client.get("/graph").json()
        assert empty_graph["nodes"] == [] and empty_graph["edges"] == []
        assert list(settings.upload_dir.iterdir()) == []


def test_merge_and_alert_review_endpoints_are_audited(tmp_path:Path,monkeypatch):
    settings=Settings(tmp_path/"reviews.db",tmp_path/"uploads","http://127.0.0.1:11434","test",1,False)
    monkeypatch.setattr(main,"settings",settings);monkeypatch.setattr(main,"database",Database(settings.db_path))
    with TestClient(main.app) as client:
        with main.database.connect() as connection:
            doc=connection.execute("INSERT INTO documents(filename,source_type,raw_text) VALUES ('x','other','x')").lastrowid
            a=connection.execute("INSERT INTO entities(type,value,canonical_value,normalized_value,first_seen_doc_id) VALUES ('person','Ramesh Kumar','Ramesh Kumar','rameshkumar',?)",(doc,)).lastrowid
            b=connection.execute("INSERT INTO entities(type,value,canonical_value,normalized_value,first_seen_doc_id) VALUES ('person','Ramesh Kumer','Ramesh Kumer','rameshkumer',?)",(doc,)).lastrowid
            candidate=connection.execute("INSERT INTO entity_merge_candidates(entity_a_id,entity_b_id,match_score,matching_features_json,recommendation) VALUES (?,?,.9,?,'UNCERTAIN')",(a,b,json.dumps({"score":.9}))).lastrowid
            alert=connection.execute("INSERT INTO alerts(alert_type,severity,score,title,explanation,supporting_features_json,confidence) VALUES ('fixture','medium',.7,'Review me','Local deterministic fixture',?,.7)",(json.dumps({"threshold":3}),)).lastrowid
        assert client.post(f"/entity-merge-candidates/{candidate}/approve").status_code==200
        assert client.patch(f"/alerts/{alert}/review",json={"review_status":"rejected","reviewer_role":"investigator"}).status_code==200
        assert client.get(f"/alerts/{alert}").json()["review_status"]=="rejected"
        with main.database.connect() as connection:
            event_types={r[0] for r in connection.execute("SELECT event_type FROM audit_events")}
            assert {"entity.merge.approved","alert.reviewed"}<=event_types
            assert connection.execute("SELECT decision FROM entity_merge_decisions").fetchone()[0]=="SAME_ENTITY"


def test_offline_structured_cdr_api_smoke(tmp_path:Path,monkeypatch):
    settings=Settings(tmp_path/"cdr-api.db",tmp_path/"uploads","http://127.0.0.1:11434","not-used",1,False)
    monkeypatch.setattr(main,"settings",settings);monkeypatch.setattr(main,"database",Database(settings.db_path));monkeypatch.setattr(main,"processor",DocumentProcessor(HybridExtractor(None),AuditLedger()))
    csv=b"caller,callee,timestamp,duration,tower_location,imei,imsi\n9876543210,9811111111,2026-01-01T10:00:00,60,Delhi,123456789012345,404123456789012"
    with TestClient(main.app) as client:
        uploaded=client.post("/files",data={"source_type":"cdr"},files={"file":("calls.csv",csv,"text/csv")});assert uploaded.status_code==202
        graph=client.get("/graph?include_events=true").json();assert any(e["predicate"]=="contacted" for e in graph["edges"]);assert any(n["node_kind"]=="event" for n in graph["nodes"])
        events=client.get("/analytics/timeline").json();assert events and events[0]["event_type"]=="call"
        assert client.post("/analytics/run-patterns").status_code==200


def test_files_page_uses_constant_query_count_and_returns_totals(tmp_path:Path):
    db=Database(tmp_path/"files.db");db.initialize()
    with db.connect() as connection:
        for index in range(25):
            connection.execute("INSERT INTO documents(filename,source_type,raw_text,processing_status) VALUES (?,?,?,'done')",(f"file-{index}.txt","other","fixture"))
        statements=[];connection.set_trace_callback(statements.append)
        first,total=main.list_file_page(connection,10,0)
        first_query_count=sum(statement.lstrip().upper().startswith(("SELECT","WITH")) for statement in statements)
        statements.clear();second,total_again=main.list_file_page(connection,10,10)
        second_query_count=sum(statement.lstrip().upper().startswith(("SELECT","WITH")) for statement in statements)
    assert len(first)==10 and len(second)==10 and total==total_again==25
    assert first_query_count==second_query_count==2
    assert first[0]["id"]>second[0]["id"]


def test_graph_cache_reuses_version_and_invalidates_after_review(tmp_path:Path,monkeypatch):
    settings=Settings(tmp_path/"cache.db",tmp_path/"uploads","http://127.0.0.1:11434","test",1,False)
    monkeypatch.setattr(main,"settings",settings);monkeypatch.setattr(main,"database",Database(settings.db_path));monkeypatch.setattr(main,"processor",DocumentProcessor(FakeExtractor(),AuditLedger()))
    with TestClient(main.app) as client:
        uploaded=client.post("/files",data={"source_type":"financial"},files={"file":("cache.csv",b"Meera Shah,Northstar Traders","text/csv")})
        assert uploaded.status_code==202 and uploaded.json()["workspace_version"]
        workspace_cache.graph_build_count=0
        first=client.get("/graph").json();second=client.get("/graph").json()
        assert first["cache_hit"] is False and second["cache_hit"] is True
        assert workspace_cache.graph_build_count==1
        relation_id=first["edges"][0]["relation_id"]
        assert client.patch(f"/relations/{relation_id}/review",json={"review_status":"confirmed","reviewer_role":"investigator"}).status_code==200
        third=client.get("/graph").json()
        assert third["cache_hit"] is False and third["workspace_version"]>second["workspace_version"]
        assert workspace_cache.graph_build_count==2

from __future__ import annotations

import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .audit import AuditLedger
from .canonical import build_canonical, load_canonical, write_canonical
from .config import Settings
from .database import Database
from .errors import ExtractionError, ModelTimeoutError, ModelUnavailableError, UnsupportedFileError
from .extractor import OllamaExtractor
from .services import DocumentProcessor, build_graph, infer_source_type, read_text_file, run_query

LOGGER = logging.getLogger("tracepoint")
settings = Settings.from_env()
database = Database(settings.db_path)
ledger = AuditLedger()
processor = DocumentProcessor(OllamaExtractor(settings), ledger)
SOURCE_TYPES = {"fir", "cdr", "financial", "surveillance", "social", "other"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    database.initialize()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title="Trace Point API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000", "http://localhost:3000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


class QueryRequest(BaseModel):
    query_text: str = Field(min_length=2, max_length=1000)


@app.exception_handler(UnsupportedFileError)
async def unsupported_handler(_, exc: UnsupportedFileError):
    return JSONResponse(status_code=415, content={"error": str(exc)})


@app.get("/health")
def health():
    return {"status": "ok", "storage": "sqlite", "model": settings.ollama_model}


def _process_document(document_id: int, canonical: dict, source_type: str) -> None:
    try:
        with database.connect() as connection:
            processor.process(connection, document_id, canonical, source_type)
    except Exception as exc:
        LOGGER.exception("Document %s extraction failed", document_id)
        with database.connect() as connection:
            connection.execute(
                "UPDATE documents SET processing_status='failed',error_message=? WHERE id=?",
                (str(exc)[:1000], document_id),
            )
            ledger.append(connection, "document.failed", "document", document_id, {"error": str(exc)[:500]})


@app.post("/files", status_code=202)
async def upload_file(
    background_tasks: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    source_type: Annotated[str | None, Form()] = None,
):
    filename = Path(file.filename or "unnamed").name
    resolved_type = infer_source_type(filename, source_type)
    if resolved_type not in SOURCE_TYPES:
        raise HTTPException(422, detail={"error": f"Invalid source_type '{resolved_type}'."})
    content = await file.read()
    text = read_text_file(filename, content)
    stored_name = f"{uuid.uuid4().hex}_{filename}"
    stored_path = settings.upload_dir / stored_name
    stored_path.write_bytes(content)
    with database.connect() as connection:
        cursor = connection.execute(
            "INSERT INTO documents (filename,source_type,raw_text,stored_path) VALUES (?,?,?,?)",
            (filename, resolved_type, text, str(stored_path)),
        )
        document_id = int(cursor.lastrowid)
        canonical = build_canonical(
            document_id, filename, resolved_type, text, settings.llm_chunk_chars
        )
        structured_path = settings.upload_dir / f"{uuid.uuid4().hex}_{Path(filename).stem}.canonical.json"
        write_canonical(canonical, structured_path)
        canonical_json = canonical.model_dump_json()
        connection.execute(
            "UPDATE documents SET structured_path=?,structured_json=?,content_sha256=? WHERE id=?",
            (str(structured_path), canonical_json, canonical.content_sha256, document_id),
        )
        ledger.append(connection, "document.uploaded", "document", document_id,
                      {"filename": filename, "source_type": resolved_type,
                       "content_sha256": canonical.content_sha256,
                       "canonical_schema": canonical.schema_version})
    background_tasks.add_task(
        _process_document, document_id, canonical.model_dump(mode="json"), resolved_type
    )
    with database.connect() as connection:
        row = connection.execute(
            """SELECT d.id,d.filename,d.source_type,d.uploaded_at,d.processing_status,d.error_message,
               d.content_sha256,(d.structured_json IS NOT NULL) structured_ready,
               (SELECT COUNT(*) FROM entity_mentions m WHERE m.document_id=d.id) entity_count,
               (SELECT COUNT(*) FROM relationships r WHERE r.source_doc_id=d.id) relationship_count
               FROM documents d WHERE d.id=?""",
            (document_id,),
        ).fetchone()
    return dict(row)


@app.get("/files")
def list_files():
    with database.connect() as connection:
        rows = connection.execute(
            """SELECT d.id,d.filename,d.source_type,d.uploaded_at,d.processing_status,d.error_message,
               d.content_sha256,(d.structured_json IS NOT NULL) structured_ready,
               (SELECT COUNT(*) FROM entity_mentions m WHERE m.document_id=d.id) entity_count,
               (SELECT COUNT(*) FROM relationships r WHERE r.source_doc_id=d.id) relationship_count
               FROM documents d ORDER BY d.uploaded_at DESC,d.id DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/files/{document_id}/retry")
def retry_file(document_id: int):
    with database.connect() as connection:
        document = connection.execute(
            "SELECT id,filename,source_type,raw_text,processing_status,structured_json FROM documents WHERE id=?", (document_id,)
        ).fetchone()
    if not document:
        raise HTTPException(404, detail={"error": "Document not found."})
    if document["processing_status"] not in {"failed", "pending"}:
        raise HTTPException(409, detail={"error": "Only failed or pending documents can be retried."})
    canonical = (
        load_canonical(document["structured_json"])
        if document["structured_json"]
        else build_canonical(document_id, document["filename"], document["source_type"],
                             document["raw_text"], settings.llm_chunk_chars)
    )
    if not document["structured_json"]:
        structured_path = settings.upload_dir / f"{uuid.uuid4().hex}_{Path(document['filename']).stem}.canonical.json"
        write_canonical(canonical, structured_path)
        with database.connect() as connection:
            connection.execute(
                "UPDATE documents SET structured_path=?,structured_json=?,content_sha256=? WHERE id=?",
                (str(structured_path), canonical.model_dump_json(), canonical.content_sha256, document_id),
            )
    try:
        with database.connect() as connection:
            processor.process(connection, document_id, canonical.model_dump(mode="json"), document["source_type"])
    except (ModelUnavailableError, ExtractionError) as exc:
        with database.connect() as connection:
            connection.execute(
                "UPDATE documents SET processing_status='failed',error_message=? WHERE id=?",
                (str(exc)[:1000], document_id),
            )
        status = 503 if isinstance(exc, ModelUnavailableError) else 504 if isinstance(exc, ModelTimeoutError) else 422
        return JSONResponse(status_code=status, content={"error": str(exc), "document_id": document_id})
    with database.connect() as connection:
        row = connection.execute(
            """SELECT d.id,d.filename,d.source_type,d.uploaded_at,d.processing_status,d.error_message,
               d.content_sha256,(d.structured_json IS NOT NULL) structured_ready,
               (SELECT COUNT(*) FROM entity_mentions m WHERE m.document_id=d.id) entity_count,
               (SELECT COUNT(*) FROM relationships r WHERE r.source_doc_id=d.id) relationship_count
               FROM documents d WHERE d.id=?""", (document_id,)
        ).fetchone()
    return dict(row)


@app.get("/files/{document_id}/structured")
def structured_document(document_id: int):
    with database.connect() as connection:
        row = connection.execute("SELECT structured_json FROM documents WHERE id=?", (document_id,)).fetchone()
    if not row:
        raise HTTPException(404, detail={"error": "Document not found."})
    if not row["structured_json"]:
        raise HTTPException(409, detail={"error": "Canonical JSON has not been created for this document."})
    return json.loads(row["structured_json"])


@app.get("/files/{document_id}/analysis")
def document_analysis(document_id: int):
    with database.connect() as connection:
        row = connection.execute(
            "SELECT filename,source_type,processing_status,analysis_json FROM documents WHERE id=?", (document_id,)
        ).fetchone()
    if not row:
        raise HTTPException(404, detail={"error": "Document not found."})
    if row["processing_status"] != "done" or not row["analysis_json"]:
        raise HTTPException(409, detail={"error": "Analysis is not ready for this document."})
    return {"filename": row["filename"], "source_type": row["source_type"],
            **json.loads(row["analysis_json"])}


@app.delete("/files/{document_id}")
def delete_file(document_id: int):
    with database.connect() as connection:
        document = connection.execute(
            "SELECT id,filename,stored_path,structured_path,processing_status FROM documents WHERE id=?", (document_id,)
        ).fetchone()
        if not document:
            raise HTTPException(404, detail={"error": "Document not found."})
        if document["processing_status"] == "processing":
            raise HTTPException(409, detail={"error": "A document cannot be removed while it is processing."})
        affected = [row["entity_id"] for row in connection.execute(
            "SELECT entity_id FROM entity_mentions WHERE document_id=?", (document_id,)
        ).fetchall()]
        for entity_id in affected:
            replacement = connection.execute(
                "SELECT document_id FROM entity_mentions WHERE entity_id=? AND document_id<>? ORDER BY document_id LIMIT 1",
                (entity_id, document_id),
            ).fetchone()
            if replacement:
                connection.execute(
                    "UPDATE entities SET first_seen_doc_id=? WHERE id=? AND first_seen_doc_id=?",
                    (replacement["document_id"], entity_id, document_id),
                )
            else:
                connection.execute("DELETE FROM entities WHERE id=?", (entity_id,))
        ledger.append(connection, "document.deleted", "document", document_id,
                      {"filename": document["filename"]})
        connection.execute("DELETE FROM documents WHERE id=?", (document_id,))
    stored_removed = True
    for candidate in (document["stored_path"], document["structured_path"]):
        if not candidate:
            continue
        stored_path = Path(candidate).resolve()
        upload_root = settings.upload_dir.resolve()
        try:
            if stored_path.is_relative_to(upload_root) and stored_path.exists():
                stored_path.unlink()
        except OSError:
            LOGGER.exception("Document %s database row removed but stored upload could not be deleted", document_id)
            stored_removed = False
    return {"id": document_id, "deleted": True, "stored_file_removed": stored_removed}


@app.post("/query", status_code=201)
def query_dataset(request: QueryRequest):
    with database.connect() as connection:
        summary, matched_ids = run_query(connection, request.query_text)
        cursor = connection.execute(
            "INSERT INTO queries (query_text,result_summary,matched_entity_ids) VALUES (?,?,?)",
            (request.query_text, summary, json.dumps(matched_ids)),
        )
        query_id = int(cursor.lastrowid)
        ledger.append(connection, "query.executed", "query", query_id,
                      {"query_text": request.query_text, "matched_entity_ids": matched_ids})
        row = connection.execute("SELECT * FROM queries WHERE id=?", (query_id,)).fetchone()
    result = dict(row)
    result["matched_entity_ids"] = matched_ids
    return result


@app.get("/graph")
def graph(entity_id: int | None = Query(default=None, ge=1)):
    with database.connect() as connection:
        return build_graph(connection, entity_id)


@app.get("/entities/{entity_id}")
def entity_detail(entity_id: int):
    with database.connect() as connection:
        entity = connection.execute(
            "SELECT id,type,value,first_seen_doc_id,created_at FROM entities WHERE id=?", (entity_id,)
        ).fetchone()
        if not entity:
            raise HTTPException(404, detail={"error": "Entity not found."})
        connections = connection.execute(
            """SELECT r.id,r.relationship_type,r.confidence,r.source_doc_id,
               CASE WHEN r.entity_a_id=? THEN b.id ELSE a.id END connected_entity_id,
               CASE WHEN r.entity_a_id=? THEN b.value ELSE a.value END connected_entity_value,
               CASE WHEN r.entity_a_id=? THEN b.type ELSE a.type END connected_entity_type
               FROM relationships r JOIN entities a ON a.id=r.entity_a_id JOIN entities b ON b.id=r.entity_b_id
               WHERE r.entity_a_id=? OR r.entity_b_id=? ORDER BY r.created_at DESC""",
            (entity_id, entity_id, entity_id, entity_id, entity_id),
        ).fetchall()
        sources = connection.execute(
            """SELECT d.id,d.filename,d.source_type,d.uploaded_at,m.context,m.confidence
               FROM entity_mentions m JOIN documents d ON d.id=m.document_id
               WHERE m.entity_id=? ORDER BY d.uploaded_at DESC""", (entity_id,)
        ).fetchall()
        metrics = build_graph(connection)
        node_metrics = next((node for node in metrics["nodes"] if node["id"] == entity_id), {})
    return {**dict(entity), "connection_count": len(connections),
            "degree_centrality": node_metrics.get("degree_centrality", 0),
            "betweenness_centrality": node_metrics.get("betweenness_centrality", 0),
            "connections": [dict(row) for row in connections], "sources": [dict(row) for row in sources]}


@app.get("/history")
def history():
    with database.connect() as connection:
        rows = connection.execute("SELECT * FROM queries ORDER BY created_at DESC,id DESC").fetchall()
    return [{**dict(row), "matched_entity_ids": json.loads(row["matched_entity_ids"])} for row in rows]

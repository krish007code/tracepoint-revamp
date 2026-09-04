from __future__ import annotations

import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .analytics import communities, influence_metrics, timeline
from .api_models import APIModel, AlertResponse, CommunityResponse, FilePage, FileRecord, GraphResponse, InfluenceResponse, MentionResponse, MergeCandidateResponse, PatternRunResponse, QueryRequest, QueryResponse, RelationResponse, ReviewResult, TimelineResponse
from .audit import AuditLedger
from .canonical import build_canonical, load_canonical, write_canonical
from .config import Settings
from .database import Database
from .domain import GraphFilters, ReviewPatch
from .errors import ExtractionError, ModelTimeoutError, ModelUnavailableError, UnsupportedFileError
from .extraction import HybridExtractor
from .extractor import OllamaExtractor
from .graph.service import build_graph
from .patterns import PatternEngine
from .patterns.engine import run_isolation_forest
from .processing import DocumentProcessor
from .resolution.service import merge_entities
from .services import infer_source_type, read_text_file, run_query
from .workspace_cache import workspace_cache

LOGGER=logging.getLogger("tracepoint")
settings=Settings.from_env();database=Database(settings.db_path);ledger=AuditLedger()
if settings.extractor_backend not in {"hybrid","deterministic"}:
    raise RuntimeError("TRACEPOINT_EXTRACTOR_BACKEND must be 'hybrid' or 'deterministic'. Optional adapters require explicit local configuration.")
try:INFLUENCE_WEIGHTS={str(k):float(v) for k,v in json.loads(settings.influence_weights_json).items()}
except (json.JSONDecodeError,AttributeError,TypeError,ValueError) as exc:raise RuntimeError("TRACEPOINT_INFLUENCE_WEIGHTS must be a JSON object of numeric component weights.") from exc
named_extractor=None if settings.extractor_backend=="deterministic" else OllamaExtractor(settings)
processor=DocumentProcessor(HybridExtractor(named_extractor),ledger,settings.source_reliability_narrative,settings.source_reliability_structured)
SOURCE_TYPES={"fir","cdr","financial","surveillance","social","other"}


@asynccontextmanager
async def lifespan(_:FastAPI):
    database.initialize();settings.upload_dir.mkdir(parents=True,exist_ok=True);workspace_cache.reset();yield


app=FastAPI(title="Trace Point Evidence Graph API",version="2.0.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=["http://127.0.0.1:3000","http://localhost:3000"],allow_credentials=False,allow_methods=["GET","POST","PATCH","DELETE"],allow_headers=["Content-Type"])


@app.exception_handler(UnsupportedFileError)
async def unsupported_handler(_,exc:UnsupportedFileError):return JSONResponse(status_code=415,content={"error":str(exc)})


@app.get("/health",response_model=APIModel)
def health():return {"status":"ok","storage":"sqlite","model":settings.ollama_model,"schema_version":2,"offline":True}


FILE_AGGREGATES_SQL="""
WITH selected AS ({selected_sql}),
mentions AS (
    SELECT m.document_id,COUNT(*) entity_count FROM entity_mentions m
    JOIN selected s ON s.id=m.document_id GROUP BY m.document_id
), relations_by_document AS (
    SELECT ev.document_id,COUNT(DISTINCT ev.relation_id) relationship_count FROM relation_evidence ev
    JOIN selected s ON s.id=ev.document_id GROUP BY ev.document_id
), events_by_document AS (
    SELECT e.source_document_id document_id,COUNT(*) event_count FROM events e
    JOIN selected s ON s.id=e.source_document_id GROUP BY e.source_document_id
)
SELECT s.id,s.filename,s.source_type,s.uploaded_at,s.processing_status,s.error_message,s.content_sha256,
       (s.structured_json IS NOT NULL) structured_ready,
       COALESCE(m.entity_count,0) entity_count,
       COALESCE(r.relationship_count,0) relationship_count,
       COALESCE(e.event_count,0) event_count
FROM selected s
LEFT JOIN mentions m ON m.document_id=s.id
LEFT JOIN relations_by_document r ON r.document_id=s.id
LEFT JOIN events_by_document e ON e.document_id=s.id
ORDER BY s.uploaded_at DESC,s.id DESC
"""


def _file_row(connection,document_id:int):
    sql=FILE_AGGREGATES_SQL.format(selected_sql="SELECT * FROM documents WHERE id=?")
    return connection.execute(sql,(document_id,)).fetchone()


def list_file_page(connection,limit:int,offset:int)->tuple[list[dict],int]:
    total=int(connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0])
    selected="SELECT * FROM documents ORDER BY uploaded_at DESC,id DESC LIMIT ? OFFSET ?"
    rows=connection.execute(FILE_AGGREGATES_SQL.format(selected_sql=selected),(limit,offset)).fetchall()
    return [dict(row) for row in rows],total


def _process_document(document_id:int,canonical:dict,source_type:str)->None:
    try:
        with database.connect() as connection:processor.process(connection,document_id,canonical,source_type)
    except Exception as exc:
        LOGGER.exception("Document %s extraction failed",document_id)
        with database.connect() as connection:
            connection.execute("UPDATE documents SET processing_status='failed',error_message=? WHERE id=?",(str(exc)[:1000],document_id));ledger.append(connection,"document.failed","document",document_id,{"error":str(exc)[:500]})
    finally:workspace_cache.invalidate()


@app.post("/files",status_code=202,response_model=FileRecord)
async def upload_file(background_tasks:BackgroundTasks,file:Annotated[UploadFile,File()],source_type:Annotated[str|None,Form()]=None):
    filename=Path(file.filename or "unnamed").name;resolved_type=infer_source_type(filename,source_type)
    if resolved_type not in SOURCE_TYPES:raise HTTPException(422,detail={"error":f"Invalid source_type '{resolved_type}'."})
    content=await file.read();text=read_text_file(filename,content);stored_path=settings.upload_dir/f"{uuid.uuid4().hex}_{filename}";stored_path.write_bytes(content)
    with database.connect() as connection:
        document_id=int(connection.execute("INSERT INTO documents(filename,source_type,raw_text,stored_path) VALUES (?,?,?,?)",(filename,resolved_type,text,str(stored_path))).lastrowid)
        canonical=build_canonical(document_id,filename,resolved_type,text,settings.llm_chunk_chars,settings.chunk_overlap);structured_path=settings.upload_dir/f"{uuid.uuid4().hex}_{Path(filename).stem}.canonical.json";write_canonical(canonical,structured_path)
        connection.execute("UPDATE documents SET structured_path=?,structured_json=?,content_sha256=? WHERE id=?",(str(structured_path),canonical.model_dump_json(),canonical.content_sha256,document_id));ledger.append(connection,"document.uploaded","document",document_id,{"filename":filename,"source_type":resolved_type,"content_sha256":canonical.content_sha256,"canonical_schema":canonical.schema_version})
    version=workspace_cache.invalidate()
    background_tasks.add_task(_process_document,document_id,canonical.model_dump(mode="json"),resolved_type)
    with database.connect() as connection:result=dict(_file_row(connection,document_id))
    return {**result,"workspace_version":version}


@app.get("/files",response_model=FilePage)
def list_files(limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
    with database.connect() as connection:items,total=list_file_page(connection,limit,offset)
    return {"items":items,"total":total,"limit":limit,"offset":offset,"workspace_version":workspace_cache.version}


@app.post("/files/{document_id}/retry",response_model=FileRecord)
def retry_file(document_id:int):
    with database.connect() as connection:document=connection.execute("SELECT * FROM documents WHERE id=?",(document_id,)).fetchone()
    if not document:raise HTTPException(404,detail={"error":"Document not found."})
    if document["processing_status"] not in {"failed","pending"}:raise HTTPException(409,detail={"error":"Only failed or pending documents can be retried."})
    canonical=load_canonical(document["structured_json"]) if document["structured_json"] else build_canonical(document_id,document["filename"],document["source_type"],document["raw_text"],settings.llm_chunk_chars,settings.chunk_overlap)
    try:
        with database.connect() as connection:processor.process(connection,document_id,canonical.model_dump(mode="json"),document["source_type"])
    except (ModelUnavailableError,ExtractionError) as exc:
        with database.connect() as connection:connection.execute("UPDATE documents SET processing_status='failed',error_message=? WHERE id=?",(str(exc)[:1000],document_id))
        workspace_cache.invalidate();status=503 if isinstance(exc,ModelUnavailableError) else 504 if isinstance(exc,ModelTimeoutError) else 422;return JSONResponse(status_code=status,content={"error":str(exc),"document_id":document_id})
    version=workspace_cache.invalidate()
    with database.connect() as connection:result=dict(_file_row(connection,document_id))
    return {**result,"workspace_version":version}


@app.get("/files/{document_id}/structured",response_model=APIModel)
def structured_document(document_id:int):
    with database.connect() as connection:row=connection.execute("SELECT structured_json FROM documents WHERE id=?",(document_id,)).fetchone()
    if not row:raise HTTPException(404,detail={"error":"Document not found."})
    if not row["structured_json"]:raise HTTPException(409,detail={"error":"Canonical JSON has not been created."})
    return json.loads(row["structured_json"])


@app.get("/files/{document_id}/analysis",response_model=APIModel)
def document_analysis(document_id:int):
    with database.connect() as connection:row=connection.execute("SELECT filename,source_type,processing_status,analysis_json FROM documents WHERE id=?",(document_id,)).fetchone()
    if not row:raise HTTPException(404,detail={"error":"Document not found."})
    if row["processing_status"]!="done" or not row["analysis_json"]:raise HTTPException(409,detail={"error":"Analysis is not ready."})
    return {"filename":row["filename"],"source_type":row["source_type"],**json.loads(row["analysis_json"])}


@app.delete("/files/{document_id}",response_model=APIModel)
def delete_file(document_id:int):
    with database.connect() as connection:
        document=connection.execute("SELECT id,filename,stored_path,structured_path,processing_status FROM documents WHERE id=?",(document_id,)).fetchone()
        if not document:raise HTTPException(404,detail={"error":"Document not found."})
        if document["processing_status"]=="processing":raise HTTPException(409,detail={"error":"A document cannot be removed while processing."})
        affected=[r[0] for r in connection.execute("SELECT DISTINCT entity_id FROM entity_mentions WHERE document_id=?",(document_id,))]
        affected_alerts={r[0] for r in connection.execute("SELECT DISTINCT ae.alert_id FROM alert_entities ae JOIN entity_mentions m ON m.entity_id=ae.entity_id WHERE m.document_id=?",(document_id,))}
        affected_alerts.update(r[0] for r in connection.execute("SELECT DISTINCT av.alert_id FROM alert_events av JOIN events e ON e.id=av.event_id WHERE e.source_document_id=?",(document_id,)))
        for entity_id in affected:
            replacement=connection.execute("SELECT document_id FROM entity_mentions WHERE entity_id=? AND document_id<>? ORDER BY document_id LIMIT 1",(entity_id,document_id)).fetchone()
            if replacement:connection.execute("UPDATE entities SET first_seen_doc_id=? WHERE id=?",(replacement[0],entity_id))
            else:connection.execute("DELETE FROM entities WHERE id=?",(entity_id,))
        ledger.append(connection,"document.deleted","document",document_id,{"filename":document["filename"]});connection.execute("DELETE FROM documents WHERE id=?",(document_id,));connection.execute("DELETE FROM relations WHERE NOT EXISTS(SELECT 1 FROM relation_evidence ev WHERE ev.relation_id=relations.id)")
        for alert_id in affected_alerts:
            supported=connection.execute("SELECT EXISTS(SELECT 1 FROM alert_entities WHERE alert_id=?) OR EXISTS(SELECT 1 FROM alert_events WHERE alert_id=?)",(alert_id,alert_id)).fetchone()[0]
            if not supported:connection.execute("DELETE FROM alerts WHERE id=?",(alert_id,))
    stored_removed=True;upload_root=settings.upload_dir.resolve()
    for candidate in (document["stored_path"],document["structured_path"]):
        if candidate:
            path=Path(candidate).resolve()
            try:
                if path.is_relative_to(upload_root) and path.exists():path.unlink()
            except OSError:stored_removed=False;LOGGER.exception("Could not remove stored document %s",document_id)
    workspace_cache.invalidate();return {"id":document_id,"deleted":True,"stored_file_removed":stored_removed}


def _split(value:str|None):return [x.strip() for x in (value or "").split(",") if x.strip()]


@app.get("/graph",response_model=GraphResponse)
def graph(entity_id:int|None=Query(None,ge=1),depth:int=Query(1,ge=0,le=5),document_id:int|None=None,entity_types:str|None=None,predicates:str|None=None,min_confidence:float=Query(0,ge=0,le=1),review_status:str|None=None,date_from:str|None=None,date_to:str|None=None,include_events:bool=True,include_mentions:bool=False,include_predictions:bool=False,include_rejected:bool=False,limit:int=Query(settings.graph_default_limit,ge=1,le=2000)):
    try:filters=GraphFilters(entity_id=entity_id,depth=depth,document_id=document_id,entity_types=_split(entity_types),predicates=_split(predicates),min_confidence=min_confidence,review_status=_split(review_status),date_from=date_from,date_to=date_to,include_events=include_events,include_mentions=include_mentions,include_predictions=include_predictions,include_rejected=include_rejected,limit=limit)
    except ValueError as exc:raise HTTPException(422,detail={"error":str(exc)}) from exc
    with database.connect() as connection:result,cache_hit,version=workspace_cache.graph(filters,lambda:build_graph(connection,filters))
    return {**result,"workspace_version":version,"cache_hit":cache_hit}


def _relation_detail(connection,relation_id:int):
    relation=connection.execute("""SELECT r.*,s.canonical_value subject_value,s.type subject_type,o.canonical_value object_value,o.type object_type
        FROM relations r JOIN entities s ON s.id=r.subject_entity_id JOIN entities o ON o.id=r.object_entity_id WHERE r.id=?""",(relation_id,)).fetchone()
    if not relation:return None
    result=dict(relation);result["confidence_components"]=json.loads(result.pop("confidence_components_json"));result["evidence"]=[dict(r) for r in connection.execute("SELECT ev.*,d.filename,d.source_type FROM relation_evidence ev JOIN documents d ON d.id=ev.document_id WHERE ev.relation_id=? ORDER BY ev.evidence_confidence DESC,ev.id",(relation_id,))];return result


@app.get("/relations/{relation_id}",response_model=RelationResponse)
def relation_detail(relation_id:int):
    with database.connect() as connection:result=_relation_detail(connection,relation_id)
    if not result:raise HTTPException(404,detail={"error":"Relation not found."})
    return result


@app.patch("/relations/{relation_id}/review",response_model=ReviewResult)
def review_relation(relation_id:int,request:ReviewPatch):
    with database.connect() as connection:
        row=connection.execute("SELECT id FROM relations WHERE id=?",(relation_id,)).fetchone()
        if not row:raise HTTPException(404,detail={"error":"Relation not found."})
        information="rejected" if request.review_status=="rejected" else "reviewed" if request.review_status=="confirmed" else None
        connection.execute("UPDATE relations SET review_status=?,information_status=COALESCE(?,information_status),updated_at=CURRENT_TIMESTAMP WHERE id=?",(request.review_status,information,relation_id));ledger.append(connection,"relation.reviewed","relation",relation_id,request.model_dump())
    workspace_cache.invalidate();return {"id":relation_id,"review_status":request.review_status,"updated":True}


@app.get("/entities/{entity_id}/mentions",response_model=list[MentionResponse])
def entity_mentions(entity_id:int):
    with database.connect() as connection:
        if not connection.execute("SELECT id FROM entities WHERE id=?",(entity_id,)).fetchone():raise HTTPException(404,detail={"error":"Entity not found."})
        return [dict(r) for r in connection.execute("SELECT m.*,d.filename,d.source_type FROM entity_mentions m JOIN documents d ON d.id=m.document_id WHERE m.entity_id=? ORDER BY m.document_id,m.start_offset",(entity_id,))]


@app.get("/entities/{entity_id}/timeline",response_model=list[TimelineResponse])
def entity_timeline(entity_id:int):
    with database.connect() as connection:return timeline(connection,entity_id)


@app.get("/entities/{entity_id}",response_model=APIModel)
def entity_detail(entity_id:int):
    with database.connect() as connection:
        entity=connection.execute("SELECT id,type,canonical_value value,normalized_value,first_seen_doc_id,resolution_confidence,review_status,created_at,updated_at FROM entities WHERE id=?",(entity_id,)).fetchone()
        if not entity:raise HTTPException(404,detail={"error":"Entity not found."})
        connections=[]
        for row in connection.execute("""SELECT r.id,r.predicate relationship_type,r.confidence,r.review_status,r.subject_entity_id,r.object_entity_id,
            CASE WHEN r.subject_entity_id=? THEN o.id ELSE s.id END connected_entity_id,CASE WHEN r.subject_entity_id=? THEN o.canonical_value ELSE s.canonical_value END connected_entity_value,
            CASE WHEN r.subject_entity_id=? THEN o.type ELSE s.type END connected_entity_type FROM relations r JOIN entities s ON s.id=r.subject_entity_id JOIN entities o ON o.id=r.object_entity_id WHERE r.subject_entity_id=? OR r.object_entity_id=? ORDER BY r.updated_at DESC""",(entity_id,entity_id,entity_id,entity_id,entity_id)):
            item=dict(row);evidence=connection.execute("SELECT document_id FROM relation_evidence WHERE relation_id=? ORDER BY id LIMIT 1",(row["id"],)).fetchone();item["source_doc_id"]=evidence[0] if evidence else None;connections.append(item)
        sources=[dict(r) for r in connection.execute("SELECT d.id,d.filename,d.source_type,d.uploaded_at,m.chunk_id,m.raw_value,m.context,m.start_offset,m.end_offset,m.confidence,m.extraction_method FROM entity_mentions m JOIN documents d ON d.id=m.document_id WHERE m.entity_id=? ORDER BY d.uploaded_at DESC,m.start_offset",(entity_id,))]
        metrics=influence_metrics(connection);node=next((x for x in metrics["items"] if x["entity_id"]==entity_id),{"components":{}})
    return {**dict(entity),"connection_count":len(connections),"degree_centrality":node["components"].get("in_degree",0)+node["components"].get("out_degree",0),"betweenness_centrality":node["components"].get("betweenness",0),"metric_components":node["components"],"connections":connections,"sources":sources}


@app.get("/entity-merge-candidates",response_model=list[MergeCandidateResponse])
def merge_candidates(review_status:str|None="unreviewed"):
    with database.connect() as connection:
        clause="WHERE c.review_status=?" if review_status else "";params=(review_status,) if review_status else ()
        rows=connection.execute(f"SELECT c.*,a.canonical_value entity_a_value,b.canonical_value entity_b_value,a.type FROM entity_merge_candidates c JOIN entities a ON a.id=c.entity_a_id JOIN entities b ON b.id=c.entity_b_id {clause} ORDER BY c.match_score DESC",params).fetchall()
        return [{**dict(r),"matching_features":json.loads(r["matching_features_json"])} for r in rows]


@app.post("/entity-merge-candidates/{candidate_id}/approve",response_model=ReviewResult)
def approve_merge(candidate_id:int):
    with database.connect() as connection:
        row=connection.execute("""SELECT c.*,a.canonical_value entity_a_value,b.canonical_value entity_b_value,a.type entity_type,
            a.first_seen_doc_id document_a_id,b.first_seen_doc_id document_b_id FROM entity_merge_candidates c
            JOIN entities a ON a.id=c.entity_a_id JOIN entities b ON b.id=c.entity_b_id WHERE c.id=?""",(candidate_id,)).fetchone()
        if not row:raise HTTPException(404,detail={"error":"Merge candidate not found."})
        connection.execute("INSERT OR IGNORE INTO entity_merge_decisions(candidate_id,entity_a_id,entity_b_id,entity_type,entity_a_value,entity_b_value,match_score,matching_features_json,decision,document_a_id,document_b_id) VALUES (?,?,?,?,?,?,?,?, 'SAME_ENTITY',?,?)",(candidate_id,row["entity_a_id"],row["entity_b_id"],row["entity_type"],row["entity_a_value"],row["entity_b_value"],row["match_score"],row["matching_features_json"],row["document_a_id"],row["document_b_id"]));keep,remove=row["entity_a_id"],row["entity_b_id"];merge_entities(connection,keep,remove);ledger.append(connection,"entity.merge.approved","entity",keep,{"merged_entity_id":remove,"candidate_id":candidate_id,"score":row["match_score"]})
    workspace_cache.invalidate();return {"id":candidate_id,"review_status":"confirmed","updated":True}


@app.post("/entity-merge-candidates/{candidate_id}/reject",response_model=ReviewResult)
def reject_merge(candidate_id:int):
    with database.connect() as connection:
        row=connection.execute("""SELECT c.*,a.canonical_value entity_a_value,b.canonical_value entity_b_value,a.type entity_type,
            a.first_seen_doc_id document_a_id,b.first_seen_doc_id document_b_id FROM entity_merge_candidates c
            JOIN entities a ON a.id=c.entity_a_id JOIN entities b ON b.id=c.entity_b_id WHERE c.id=?""",(candidate_id,)).fetchone()
        if not row:raise HTTPException(404,detail={"error":"Merge candidate not found."})
        connection.execute("INSERT OR IGNORE INTO entity_merge_decisions(candidate_id,entity_a_id,entity_b_id,entity_type,entity_a_value,entity_b_value,match_score,matching_features_json,decision,document_a_id,document_b_id) VALUES (?,?,?,?,?,?,?,?, 'DIFFERENT_ENTITY',?,?)",(candidate_id,row["entity_a_id"],row["entity_b_id"],row["entity_type"],row["entity_a_value"],row["entity_b_value"],row["match_score"],row["matching_features_json"],row["document_a_id"],row["document_b_id"]))
        connection.execute("UPDATE entity_merge_candidates SET review_status='rejected',reviewed_at=CURRENT_TIMESTAMP WHERE id=?",(candidate_id,));ledger.append(connection,"entity.merge.rejected","merge_candidate",candidate_id,{})
    workspace_cache.invalidate();return {"id":candidate_id,"review_status":"rejected","updated":True}


@app.get("/alerts",response_model=list[AlertResponse])
def list_alerts(review_status:str|None=None,severity:str|None=None):
    clauses=[];params=[]
    if review_status:clauses.append("review_status=?");params.append(review_status)
    if severity:clauses.append("severity=?");params.append(severity)
    where=" WHERE "+" AND ".join(clauses) if clauses else ""
    with database.connect() as connection:return [{**dict(r),"supporting_features":json.loads(r["supporting_features_json"])} for r in connection.execute("SELECT * FROM alerts"+where+" ORDER BY score DESC,id DESC",params)]


@app.get("/alerts/{alert_id}",response_model=AlertResponse)
def alert_detail(alert_id:int):
    with database.connect() as connection:
        row=connection.execute("SELECT * FROM alerts WHERE id=?",(alert_id,)).fetchone()
        if not row:raise HTTPException(404,detail={"error":"Alert not found."})
        return {**dict(row),"supporting_features":json.loads(row["supporting_features_json"]),"entity_ids":[r[0] for r in connection.execute("SELECT entity_id FROM alert_entities WHERE alert_id=?",(alert_id,))],"event_ids":[r[0] for r in connection.execute("SELECT event_id FROM alert_events WHERE alert_id=?",(alert_id,))]}


@app.patch("/alerts/{alert_id}/review",response_model=ReviewResult)
def review_alert(alert_id:int,request:ReviewPatch):
    with database.connect() as connection:
        if not connection.execute("SELECT id FROM alerts WHERE id=?",(alert_id,)).fetchone():raise HTTPException(404,detail={"error":"Alert not found."})
        connection.execute("UPDATE alerts SET review_status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(request.review_status,alert_id));ledger.append(connection,"alert.reviewed","alert",alert_id,request.model_dump())
    workspace_cache.invalidate();return {"id":alert_id,"review_status":request.review_status,"updated":True}


@app.get("/analytics/influencers",response_model=InfluenceResponse)
def influencers(date_from:str|None=None,date_to:str|None=None,predicate:str|None=None,review_status:str|None=None):
    with database.connect() as connection:return influence_metrics(connection,date_from,date_to,INFLUENCE_WEIGHTS,predicate=predicate,review_status=_split(review_status) or None)


@app.get("/analytics/communities",response_model=list[CommunityResponse])
def community_analysis(date_from:str|None=None,date_to:str|None=None,predicate:str|None=None,review_status:str|None=None):
    with database.connect() as connection:return communities(connection,date_from,date_to,predicate,_split(review_status) or None)


@app.get("/analytics/timeline",response_model=list[TimelineResponse])
def timeline_analysis(entity_id:int|None=None):
    with database.connect() as connection:return timeline(connection,entity_id)


@app.post("/analytics/run-patterns",response_model=PatternRunResponse)
def run_patterns():
    with database.connect() as connection:
        try:amount_thresholds=[float(x) for x in settings.alert_amount_thresholds.split(",") if x.strip()]
        except ValueError as exc:raise HTTPException(500,detail={"error":"TRACEPOINT_ALERT_AMOUNT_THRESHOLDS must contain comma-separated numbers."}) from exc
        ids=PatternEngine(settings.alert_contact_burst_threshold,settings.alert_shared_identifier_threshold,amount_thresholds).run(connection);isolation=run_isolation_forest(connection,settings.isolation_forest_enabled,settings.isolation_forest_min_samples,settings.isolation_forest_contamination);ledger.append(connection,"analytics.patterns.executed","analytics","patterns",{"version":"rules-v1","alert_ids":ids,"isolation_forest":isolation})
    workspace_cache.invalidate();return {"alert_ids":ids,"created_or_existing":len(ids),"isolation_forest":isolation}


@app.post("/query",status_code=201,response_model=QueryResponse)
def query_dataset(request:QueryRequest):
    with database.connect() as connection:
        summary,matched=run_query(connection,request.query_text);query_id=int(connection.execute("INSERT INTO queries(query_text,result_summary,matched_entity_ids) VALUES (?,?,?)",(request.query_text,summary,json.dumps(matched))).lastrowid);ledger.append(connection,"query.executed","query",query_id,{"query_text":request.query_text,"matched_entity_ids":matched});row=connection.execute("SELECT * FROM queries WHERE id=?",(query_id,)).fetchone()
    return {**dict(row),"matched_entity_ids":matched}


@app.get("/history",response_model=list[QueryResponse])
def history():
    with database.connect() as connection:return [{**dict(r),"matched_entity_ids":json.loads(r["matched_entity_ids"])} for r in connection.execute("SELECT * FROM queries ORDER BY created_at DESC,id DESC")]

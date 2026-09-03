from __future__ import annotations

import json
import sqlite3

from ..domain import ExtractedRelation


def store_relation(connection:sqlite3.Connection,relation:ExtractedRelation,local_entities:dict[str,tuple[int,float]],document_id:int,source_reliability:float)->int|None:
    subject=local_entities.get(relation.subject_local_id); obj=local_entities.get(relation.object_local_id)
    if not subject or not obj or subject[0]==obj[0]: return None
    resolution=min(subject[1],obj[1]); confidence=relation.confidence*resolution*relation.grounding_confidence*source_reliability
    components={"extraction_confidence":relation.confidence,"entity_resolution_confidence":resolution,"evidence_grounding_confidence":relation.grounding_confidence,"source_reliability_factor":source_reliability,"formula":"extraction × resolution × grounding × source reliability"}
    information="inferred" if relation.hypothetical or relation.alleged else "observed"
    existing=connection.execute("SELECT id FROM relations WHERE subject_entity_id=? AND predicate=? AND object_entity_id=? AND negated=? AND hypothetical=? AND COALESCE(event_time,'')=COALESCE(?,'') ORDER BY id LIMIT 1",(subject[0],relation.predicate,obj[0],relation.negated,relation.hypothetical,relation.event_time)).fetchone()
    if existing: relation_id=int(existing["id"])
    else:
        relation_id=int(connection.execute("""INSERT INTO relations(subject_entity_id,predicate,object_entity_id,confidence,extraction_confidence,entity_resolution_confidence,evidence_grounding_confidence,source_reliability_factor,confidence_components_json,extraction_method,review_status,information_status,negated,hypothetical,alleged,valid_from,valid_to,event_time,model_name,model_version,prompt_version) VALUES (?,?,?,?,?,?,?,?,?,?,'unreviewed',?,?,?,?,?,?,?,?,?,?)""",(subject[0],relation.predicate,obj[0],round(confidence,6),relation.confidence,resolution,relation.grounding_confidence,source_reliability,json.dumps(components,sort_keys=True),relation.extraction_method,information,int(relation.negated),int(relation.hypothetical),int(relation.alleged),relation.valid_from,relation.valid_to,relation.event_time,relation.model_name,relation.model_version,relation.prompt_version)).lastrowid)
    connection.execute("INSERT OR IGNORE INTO relation_evidence(relation_id,document_id,chunk_id,evidence_text,start_offset,end_offset,evidence_confidence) VALUES (?,?,?,?,?,?,?)",(relation_id,document_id,relation.chunk_id,relation.evidence_text,relation.start_offset,relation.end_offset,relation.grounding_confidence))
    return relation_id

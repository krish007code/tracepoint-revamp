from __future__ import annotations

import json
import sqlite3
from typing import Any

from .audit import AuditLedger
from .domain import ExtractionBundle, ExtractedMention
from .relations import store_relation
from .resolution import EntityResolver


class DocumentProcessor:
    def __init__(self,extractor:Any,ledger:AuditLedger,source_reliability_narrative:float=.75,source_reliability_structured:float=.98):
        self.extractor=extractor; self.ledger=ledger; self.resolver=EntityResolver(); self.narrative_reliability=source_reliability_narrative; self.structured_reliability=source_reliability_structured

    def process(self,connection:sqlite3.Connection,document_id:int,evidence:str|dict[str,Any],source_type:str)->int:
        connection.execute("UPDATE documents SET processing_status='processing',error_message=NULL WHERE id=?",(document_id,))
        bundle=self._extract(evidence,source_type); local_entities:dict[str,tuple[int,float]]={}
        coref_by_reference={c.reference.strip().casefold():c.target_local_id for c in bundle.coreferences}
        target_ids={c.target_local_id for c in bundle.coreferences}
        ordered=sorted(enumerate(bundle.entities),key=lambda pair:(pair[1].local_id not in target_ids,pair[0]))
        for _,mention in ordered:
            target_local=coref_by_reference.get(mention.value.strip().casefold())
            if target_local and target_local in local_entities:
                entity_id,resolution_confidence=local_entities[target_local]
            else:
                decision=self.resolver.resolve(connection,mention,document_id);entity_id,resolution_confidence=decision.entity_id,decision.confidence
            local_entities[mention.local_id]=(entity_id,resolution_confidence)
            connection.execute("INSERT OR IGNORE INTO entity_mentions(entity_id,document_id,chunk_id,raw_value,context,start_offset,end_offset,confidence,extraction_method) VALUES (?,?,?,?,?,?,?,?,?)",(entity_id,document_id,mention.chunk_id,mention.value,mention.context,mention.start_offset,mention.end_offset,mention.confidence,mention.extraction_method))
        for coref in bundle.coreferences:
            target=local_entities.get(coref.target_local_id)
            generic={"he","she","the accused","the same number","the said vehicle","the company","said person"}
            if target and coref.reference.strip().casefold() not in generic:
                from .resolution import normalize
                target_type=connection.execute("SELECT type FROM entities WHERE id=?",(target[0],)).fetchone()[0]
                connection.execute("INSERT OR IGNORE INTO entity_aliases(entity_id,alias,normalized_alias,source_document_id,confidence,review_status) VALUES (?,?,?,?,?,'unreviewed')",(target[0],coref.reference,normalize(target_type,coref.reference),document_id,coref.confidence))
        reliability=self.structured_reliability if source_type in {"cdr","financial","surveillance","social"} else self.narrative_reliability; relation_ids=[]
        for relation in bundle.relations:
            relation_id=store_relation(connection,relation,local_entities,document_id,reliability)
            if relation_id:relation_ids.append(relation_id)
        event_ids=[]
        for event in bundle.events:
            location=local_entities.get(event.location_local_id) if event.location_local_id else None
            cursor=connection.execute("INSERT INTO events(event_type,event_time,end_time,location_entity_id,amount,currency,description,confidence,review_status,extraction_method,source_document_id,chunk_id,model_name,model_version) VALUES (?,?,?,?,?,?,?,?,'unreviewed',?,?,?,?,?)",(event.event_type,event.event_time,event.end_time,location[0] if location else None,event.amount,event.currency,event.description,event.confidence,event.extraction_method,document_id,event.chunk_id,getattr(self.extractor,"name",None),getattr(self.extractor,"version",None)))
            event_id=int(cursor.lastrowid);event_ids.append(event_id)
            connection.execute("INSERT INTO event_evidence(event_id,document_id,chunk_id,evidence_text,start_offset,end_offset,confidence) VALUES (?,?,?,?,?,?,?)",(event_id,document_id,event.chunk_id,event.evidence_text,event.start_offset,event.end_offset,event.confidence))
            for participant in event.participants:
                entity=local_entities.get(participant.entity_local_id)
                if entity:connection.execute("INSERT OR IGNORE INTO event_participants(event_id,entity_id,role,confidence) VALUES (?,?,?,?)",(event_id,entity[0],participant.role,participant.confidence))
        analysis=build_document_analysis(connection,document_id,evidence)
        connection.execute("UPDATE documents SET processing_status='done',analysis_json=?,extraction_version=?,model_name=?,model_version=? WHERE id=?",(json.dumps(analysis,ensure_ascii=False),bundle.extractor_version,bundle.extractor_name,bundle.extractor_version,document_id))
        self.ledger.append(connection,"document.processed","document",document_id,{"entities":len(set(v[0] for v in local_entities.values())),"mentions":len(bundle.entities),"relations":len(set(relation_ids)),"events":len(event_ids),"source_type":source_type,"extractor":bundle.extractor_name,"version":bundle.extractor_version})
        return len(set(v[0] for v in local_entities.values()))

    def _extract(self,evidence:str|dict[str,Any],source_type:str)->ExtractionBundle:
        if isinstance(evidence,dict) and hasattr(self.extractor,"extract_canonical"):
            result=self.extractor.extract_canonical(evidence)
            if isinstance(result,ExtractionBundle):return result
            raw=result
        else:raw=self.extractor.extract_entities(str(evidence),source_type)
        mentions=[];text=str(evidence);chunk_id="document"
        if isinstance(evidence,dict):text="\n".join(c["text"] for c in evidence.get("chunks",[]));chunk_id=evidence.get("chunks",[{"id":"document"}])[0]["id"]
        cursor=0
        for index,item in enumerate(raw):
            value=str(item["value"]);pos=text.casefold().find(value.casefold(),cursor)
            if pos<0:pos=text.casefold().find(value.casefold())
            if pos<0:pos=index
            cursor=pos+len(value)
            mentions.append(ExtractedMention(local_id=str(item.get("local_id",f"legacy-{index}")),type=item["type"],value=value,context=str(item.get("context","")),start_offset=int(item.get("start_offset",pos)),end_offset=int(item.get("end_offset",pos+len(value))),confidence=float(item.get("confidence",.5)),extraction_method=str(item.get("extraction_method","legacy_extractor")),chunk_id=str(item.get("_chunk_id",chunk_id))))
        return ExtractionBundle(entities=mentions,relations=[],events=[],coreferences=[],extractor_name=getattr(self.extractor,"name","legacy-compatible"),extractor_version=getattr(self.extractor,"version","1"))


def build_document_analysis(connection:sqlite3.Connection,document_id:int,evidence:str|dict[str,Any])->dict[str,Any]:
    entities=connection.execute("SELECT e.id,e.type,e.canonical_value value,MAX(m.confidence) confidence,COUNT(m.id) mention_count,(SELECT COUNT(*) FROM relations r WHERE r.subject_entity_id=e.id OR r.object_entity_id=e.id) connection_count FROM entity_mentions m JOIN entities e ON e.id=m.entity_id WHERE m.document_id=? GROUP BY e.id ORDER BY connection_count DESC,confidence DESC",(document_id,)).fetchall()
    relations=connection.execute("SELECT r.predicate relationship_type,COUNT(DISTINCT r.id) count,ROUND(AVG(r.confidence),3) average_confidence FROM relations r JOIN relation_evidence ev ON ev.relation_id=r.id WHERE ev.document_id=? GROUP BY r.predicate ORDER BY count DESC",(document_id,)).fetchall()
    event_count=connection.execute("SELECT COUNT(*) FROM events WHERE source_document_id=?",(document_id,)).fetchone()[0];mention_count=connection.execute("SELECT COUNT(*) FROM entity_mentions WHERE document_id=?",(document_id,)).fetchone()[0]
    type_counts={}
    for row in entities:type_counts[row["type"]]=type_counts.get(row["type"],0)+1
    relationship_count=sum(row["count"] for row in relations);confidences=[row["confidence"] for row in entities if row["confidence"] is not None];chunks=evidence.get("chunks",[]) if isinstance(evidence,dict) else []
    observations=[f"{len(entities)} resolved entities appear in {mention_count} grounded mentions.",f"{relationship_count} evidence-backed directed relations and {event_count} events were recorded."]
    if not relationship_count:observations.append("No explicit factual relationship was supported; no automatic co-mention clique was created.")
    return {"schema_version":"tracepoint.analysis.v2","document_id":document_id,"overview":{"entity_count":len(entities),"relationship_count":relationship_count,"mention_count":mention_count,"event_count":event_count,"chunks_analyzed":len(chunks) if chunks else None,"average_entity_confidence":round(sum(confidences)/len(confidences),3) if confidences else None},"entity_breakdown":type_counts,"relationship_breakdown":[dict(r) for r in relations],"key_entities":[{"id":r["id"],"type":r["type"],"value":r["value"],"connection_count":r["connection_count"],"confidence":r["confidence"],"mention_count":r["mention_count"]} for r in entities[:12]],"observations":observations,"review_notes":["Connections and alerts are investigative leads derived from evidence. They do not establish guilt or criminal association.","Negated, hypothetical, alleged, inferred, and predicted information remains visibly distinct from confirmed evidence.","All consequential conclusions require investigator review."]}

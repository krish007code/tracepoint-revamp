from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class APIModel(BaseModel):
    model_config=ConfigDict(extra="allow")


class FileRecord(APIModel):
    id:int;filename:str;source_type:str;uploaded_at:str;processing_status:str;error_message:str|None=None;content_sha256:str|None=None;structured_ready:int|bool;entity_count:int=0;relationship_count:int=0;event_count:int=0;workspace_version:int|None=None


class FilePage(APIModel):
    items:list[FileRecord];total:int;limit:int;offset:int;workspace_version:int


class GraphNodeResponse(APIModel):
    id:int|str;node_kind:str;type:str;value:str;review_status:str|None=None


class EvidenceResponse(APIModel):
    document_id:int;chunk_id:str;evidence_text:str;start_offset:int;end_offset:int;evidence_confidence:float


class GraphEdgeResponse(APIModel):
    id:str;source:str;target:str;predicate:str;confidence:float;review_status:str;information_status:str;evidence:list[EvidenceResponse]=[]


class GraphResponse(APIModel):
    nodes:list[GraphNodeResponse];edges:list[GraphEdgeResponse];truncated:bool=False;filters:dict[str,Any]={};workspace_version:int|None=None;cache_hit:bool=False


class ReviewResult(APIModel):
    id:int;review_status:str;updated:bool=True


class PatternRunResponse(APIModel):
    alert_ids:list[int];created_or_existing:int;isolation_forest:dict[str,Any]


class RelationResponse(APIModel):
    id:int;subject_entity_id:int;subject_value:str;predicate:str;object_entity_id:int;object_value:str;confidence:float;review_status:str;information_status:str;evidence:list[EvidenceResponse]


class MentionResponse(APIModel):
    id:int;entity_id:int;document_id:int;chunk_id:str;raw_value:str;context:str;start_offset:int;end_offset:int;confidence:float;extraction_method:str


class MergeCandidateResponse(APIModel):
    id:int;entity_a_id:int;entity_b_id:int;entity_a_value:str;entity_b_value:str;match_score:float;recommendation:str;review_status:str;matching_features:dict[str,Any]


class AlertResponse(APIModel):
    id:int;alert_type:str;severity:str;score:float;title:str;explanation:str;supporting_features:dict[str,Any];review_status:str;confidence:float


class CommunityResponse(APIModel):
    community_id:int;size:int;entity_ids:list[int];label:str


class TimelineResponse(APIModel):
    id:int;event_type:str;description:str;confidence:float;review_status:str;entity_ids:list[int]


class InfluenceResponse(APIModel):
    items:list[dict[str,Any]];weights:dict[str,float];formula:str


class QueryResponse(APIModel):
    id:int;query_text:str;result_summary:str;matched_entity_ids:list[int];created_at:str


class QueryRequest(BaseModel):
    query_text:str=Field(min_length=2,max_length=1000)

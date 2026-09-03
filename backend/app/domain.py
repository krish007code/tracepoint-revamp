from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


EntityType = Literal["person", "phone", "vehicle", "organization", "location", "account", "transaction", "device", "imei", "imsi", "email", "social_handle", "ip_address", "case", "event", "date_time"]
ReviewStatus = Literal["unreviewed", "confirmed", "rejected", "uncertain"]
Predicate = Literal["mentioned_with", "same_as", "alias_of", "called", "messaged", "contacted", "uses", "owns", "registered_to", "transferred_money_to", "received_money_from", "travelled_with", "seen_at", "located_at", "member_of", "employed_by", "associated_with", "related_to", "participant_in"]
EventType = Literal["call", "message", "transaction", "observation", "travel", "meeting", "registration", "seizure", "arrest", "incident"]


class ExtractedMention(BaseModel):
    model_config = ConfigDict(extra="forbid")
    local_id: str
    type: EntityType
    value: str = Field(min_length=1)
    context: str
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    extraction_method: str
    chunk_id: str


class ExtractedRelation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_local_id: str
    predicate: Predicate
    object_local_id: str
    evidence_text: str
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    grounding_confidence: float = Field(default=1, ge=0, le=1)
    extraction_method: str
    chunk_id: str
    negated: bool = False
    hypothetical: bool = False
    alleged: bool = False
    event_time: str | None = None
    valid_from: str | None = None
    valid_to: str | None = None
    model_name: str | None = None
    model_version: str | None = None
    prompt_version: str | None = None


class EventParticipantInput(BaseModel):
    entity_local_id: str
    role: str
    confidence: float = Field(ge=0, le=1)


class ExtractedEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_type: EventType
    event_time: str | None = None
    end_time: str | None = None
    location_local_id: str | None = None
    amount: float | None = None
    currency: str | None = None
    description: str
    confidence: float = Field(ge=0, le=1)
    extraction_method: str
    chunk_id: str
    evidence_text: str
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=0)
    participants: list[EventParticipantInput] = []


class CoreferenceInput(BaseModel):
    reference: str
    target_local_id: str
    confidence: float = Field(ge=0, le=1)
    chunk_id: str


class ExtractionBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entities: list[ExtractedMention] = []
    relations: list[ExtractedRelation] = []
    events: list[ExtractedEvent] = []
    coreferences: list[CoreferenceInput] = []
    extractor_name: str
    extractor_version: str


class ReviewPatch(BaseModel):
    review_status: ReviewStatus
    reviewer_role: Literal["investigator", "admin"] = "investigator"
    note: str | None = Field(default=None, max_length=1000)


class GraphFilters(BaseModel):
    entity_id: int | None = None
    depth: int = Field(default=1, ge=0, le=5)
    document_id: int | None = None
    entity_types: list[EntityType] = []
    predicates: list[str] = []
    min_confidence: float = Field(default=0, ge=0, le=1)
    review_status: list[ReviewStatus] = []
    date_from: str | None = None
    date_to: str | None = None
    include_events: bool = True
    include_mentions: bool = False
    include_predictions: bool = False
    include_rejected: bool = False
    limit: int = Field(default=250, ge=1, le=2000)

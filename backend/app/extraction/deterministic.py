from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from typing import Any, Iterable

from ..domain import ExtractionBundle, ExtractedEvent, ExtractedMention, ExtractedRelation, EventParticipantInput


PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
    "ip_address": re.compile(r"\b(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}\b"),
    "imei": re.compile(r"\bIMEI\s*[:=-]?\s*(?P<value>\d{15})\b", re.I),
    "imsi": re.compile(r"\bIMSI\s*[:=-]?\s*(?P<value>\d{15})\b", re.I),
    "phone": re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d(?:[\s-]?\d){8}(?!\d)"),
    "vehicle": re.compile(r"\b[A-Z]{2}[\s-]?\d{1,2}[\s-]?[A-Z]{1,3}[\s-]?\d{1,4}\b", re.I),
    "case": re.compile(r"\b(?:FIR|CRL\.?|CASE)\s*(?:NO\.?\s*)?[A-Z0-9/-]{3,}\b", re.I),
    "account": re.compile(r"\b(?:A/C|ACCOUNT)\s*(?:NO\.?\s*)?[:=-]?\s*(?P<value>[A-Z0-9]{6,24})\b", re.I),
    "transaction": re.compile(r"\b(?:TXN|TRANSACTION|UTR)\s*(?:ID|NO\.?|REF(?:ERENCE)?)?\s*[:=-]?\s*(?P<value>[A-Z0-9-]{6,32})\b", re.I),
    "date_time": re.compile(r"\b(?:\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}(?:\s+\d{1,2}:\d{2}(?:\s*[AP]M)?)?)\b", re.I),
}

ALIASES = {
    "caller": ("caller", "from_number", "calling_number"), "callee": ("callee", "to_number", "called_number"),
    "timestamp": ("timestamp", "time", "date_time", "datetime"), "duration": ("duration", "duration_seconds"),
    "location": ("tower", "tower_location", "location", "observed_location"), "imei": ("imei",), "imsi": ("imsi",),
    "sender": ("sender_account", "from_account", "sender", "account_holder"), "receiver": ("receiver_account", "to_account", "receiver", "counterparty"),
    "amount": ("amount", "value"), "currency": ("currency",), "reference": ("transaction_reference", "transaction_id", "reference", "txn_id"),
    "channel": ("channel",), "person": ("person", "name", "subject"), "vehicle": ("vehicle", "registration"),
    "associated": ("associated_people", "associated_person", "companion"),
}


def _field(row: dict[str, str], key: str) -> str:
    lowered = {str(k).strip().casefold(): str(v).strip() for k, v in row.items() if k is not None and v is not None}
    return next((lowered[name] for name in ALIASES[key] if lowered.get(name)), "")


def _normal_type(field: str, value: str) -> str:
    if field in {"caller", "callee"}: return "phone"
    if field in {"sender", "receiver"}: return "account"
    if field == "reference": return "transaction"
    if field == "timestamp": return "date_time"
    if field in {"imei", "imsi", "vehicle", "person", "location"}: return field
    if field == "associated": return "person"
    return "organization"


class DeterministicExtractor:
    name = "tracepoint-deterministic"
    version = "2.0.0"

    def extract_canonical(self, document: dict[str, Any]) -> ExtractionBundle:
        entities: list[ExtractedMention] = []
        relations: list[ExtractedRelation] = []
        events: list[ExtractedEvent] = []
        seen: set[tuple[str, int, int]] = set()
        for chunk in document["chunks"]:
            base = int(chunk["start_character"])
            text = str(chunk["text"])
            for kind, pattern in PATTERNS.items():
                for match in pattern.finditer(text):
                    entity_type = kind
                    local_start, local_end = match.span("value") if "value" in match.groupdict() else match.span()
                    value = match.groupdict().get("value") or match.group()
                    start, end = base + local_start, base + local_end
                    key = (entity_type, start, end)
                    if key in seen: continue
                    seen.add(key)
                    entities.append(self._mention(entity_type, value, text, local_start, local_end, base, chunk["id"], .99))
        if document["source_type"] in {"cdr", "financial", "surveillance"}:
            structured = self._structured(document)
            # Keep structured local IDs: relations/events reference them. Hybrid deduplication
            # later selects the higher-confidence structured mention at identical offsets.
            entities.extend(structured.entities)
            relations.extend(structured.relations)
            events.extend(structured.events)
        return ExtractionBundle(entities=entities, relations=relations, events=events, coreferences=[], extractor_name=self.name, extractor_version=self.version)

    def _structured(self, document: dict[str, Any]) -> ExtractionBundle:
        raw = ""
        for chunk in sorted(document["chunks"], key=lambda c: int(c["sequence"])):
            start = int(chunk["start_character"]); text = str(chunk["text"])
            if len(raw) < start: raw += " " * (start - len(raw))
            raw += text[max(0, len(raw) - start):]
        try:
            if raw.lstrip().startswith(("[", "{")):
                payload=json.loads(raw);payload=payload.get("records",payload) if isinstance(payload,dict) else payload
                rows=[{str(k):str(v) for k,v in row.items()} for row in payload if isinstance(row,dict)] if isinstance(payload,list) else []
            else:
                dialect=csv.Sniffer().sniff(raw[:4096],delimiters=",\t;|")
                rows=list(csv.DictReader(io.StringIO(raw),dialect=dialect))
        except (csv.Error, UnicodeError, json.JSONDecodeError):
            rows=[]
        entities: list[ExtractedMention] = []; relations: list[ExtractedRelation] = []; events: list[ExtractedEvent] = []
        cursor = 0
        for index, row in enumerate(rows):
            row_text = ",".join(str(v or "") for v in row.values())
            row_start = raw.find(row_text, cursor)
            if row_start < 0: row_start = cursor
            cursor = row_start + len(row_text)
            chunk = self._chunk_for(document, row_start)
            values: dict[str, ExtractedMention] = {}
            keys = ("caller", "callee", "timestamp", "location", "imei", "imsi") if document["source_type"] == "cdr" else (("sender", "receiver", "amount", "currency", "timestamp", "reference", "location", "channel") if document["source_type"] == "financial" else ("person", "vehicle", "location", "timestamp", "associated"))
            for key in keys:
                value = _field(row, key)
                if not value or key in {"amount", "currency", "channel"}: continue
                local = f"row-{index}-{key}"
                pos = raw.find(value, row_start, max(row_start + len(row_text), row_start + 1))
                if pos < 0: pos = row_start
                mention = ExtractedMention(local_id=local, type=_normal_type(key, value), value=value, context=row_text, start_offset=pos, end_offset=pos+len(value), confidence=.995, extraction_method=f"structured_{document['source_type']}_parser", chunk_id=chunk)
                entities.append(mention); values[key] = mention
            if document["source_type"] == "cdr" and "caller" in values and "callee" in values:
                evidence_end = row_start + len(row_text)
                relations.append(ExtractedRelation(subject_local_id=values["caller"].local_id,predicate="contacted",object_local_id=values["callee"].local_id,evidence_text=row_text,start_offset=row_start,end_offset=evidence_end,confidence=.99,grounding_confidence=1,extraction_method="structured_cdr_parser",chunk_id=chunk,event_time=_field(row,"timestamp")))
                participants=[EventParticipantInput(entity_local_id=values["caller"].local_id,role="caller",confidence=.99),EventParticipantInput(entity_local_id=values["callee"].local_id,role="callee",confidence=.99)]
                events.append(ExtractedEvent(event_type="call",event_time=_field(row,"timestamp") or None,description=f"Call lasting {_field(row,'duration') or 'unknown duration'}",confidence=.99,extraction_method="structured_cdr_parser",chunk_id=chunk,evidence_text=row_text,start_offset=row_start,end_offset=evidence_end,location_local_id=values.get("location").local_id if values.get("location") else None,participants=participants))
            elif document["source_type"] == "financial" and "sender" in values and "receiver" in values:
                evidence_end=row_start+len(row_text); amount=self._amount(_field(row,"amount")); currency=_field(row,"currency") or "INR"
                relations.append(ExtractedRelation(subject_local_id=values["sender"].local_id,predicate="transferred_money_to",object_local_id=values["receiver"].local_id,evidence_text=row_text,start_offset=row_start,end_offset=evidence_end,confidence=.99,grounding_confidence=1,extraction_method="structured_financial_parser",chunk_id=chunk,event_time=_field(row,"timestamp")))
                events.append(ExtractedEvent(event_type="transaction",event_time=_field(row,"timestamp") or None,amount=amount,currency=currency,description=f"Transfer {currency} {amount:g}",confidence=.99,extraction_method="structured_financial_parser",chunk_id=chunk,evidence_text=row_text,start_offset=row_start,end_offset=evidence_end,location_local_id=values.get("location").local_id if values.get("location") else None,participants=[EventParticipantInput(entity_local_id=values["sender"].local_id,role="sender",confidence=.99),EventParticipantInput(entity_local_id=values["receiver"].local_id,role="receiver",confidence=.99)]))
            elif document["source_type"] == "surveillance" and "person" in values:
                participants=[EventParticipantInput(entity_local_id=values["person"].local_id,role="observed_person",confidence=.97)]
                if "associated" in values: participants.append(EventParticipantInput(entity_local_id=values["associated"].local_id,role="associated_person",confidence=.9))
                events.append(ExtractedEvent(event_type="observation",event_time=_field(row,"timestamp") or None,description=row_text,confidence=.97,extraction_method="structured_surveillance_parser",chunk_id=chunk,evidence_text=row_text,start_offset=row_start,end_offset=row_start+len(row_text),location_local_id=values.get("location").local_id if values.get("location") else None,participants=participants))
        return ExtractionBundle(entities=entities,relations=relations,events=events,coreferences=[],extractor_name=self.name,extractor_version=self.version)

    @staticmethod
    def _amount(value: str) -> float:
        try: return float(re.sub(r"[^0-9.-]", "", value))
        except ValueError: return 0.0

    @staticmethod
    def _chunk_for(document: dict[str, Any], offset: int) -> str:
        for chunk in document["chunks"]:
            if int(chunk["start_character"]) <= offset < int(chunk["end_character"]): return str(chunk["id"])
        return str(document["chunks"][0]["id"])

    @staticmethod
    def _mention(kind: str, value: str, text: str, start: int, end: int, base: int, chunk_id: str, confidence: float) -> ExtractedMention:
        left=max(0,start-80); right=min(len(text),end+80)
        return ExtractedMention(local_id=f"det-{kind}-{base+start}-{base+end}",type=kind,value=value,context=text[left:right],start_offset=base+start,end_offset=base+end,confidence=confidence,extraction_method="deterministic_regex",chunk_id=str(chunk_id))

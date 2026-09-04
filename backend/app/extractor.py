from __future__ import annotations

import json
import logging
import re
import socket
import urllib.error
import urllib.request
from typing import Any

from .config import Settings
from .domain import CoreferenceInput, ExtractionBundle, ExtractedEvent, ExtractedMention, ExtractedRelation, EventParticipantInput
from .errors import ExtractionError, ModelTimeoutError, ModelUnavailableError

LOGGER = logging.getLogger(__name__)
VALID_TYPES = {"person","phone","vehicle","organization","location","account","transaction","device","imei","imsi","email","social_handle","ip_address","case","event","date_time"}
VALID_PREDICATES = {"mentioned_with","same_as","alias_of","called","messaged","contacted","uses","owns","registered_to","transferred_money_to","received_money_from","travelled_with","seen_at","located_at","member_of","employed_by","associated_with","related_to","participant_in"}
VALID_EVENTS = {"call","message","transaction","observation","travel","meeting","registration","seizure","arrest","incident"}
PROMPT_VERSION = "evidence-extraction-v2"

OUTPUT_FORMAT = {
    "type":"object","additionalProperties":False,
    "properties":{
        "entities":{"type":"array","maxItems":20,"items":{"type":"object","additionalProperties":False,"properties":{
            "local_id":{"type":"string"},"type":{"type":"string","enum":sorted(VALID_TYPES)},"value":{"type":"string"},"context":{"type":"string"},"start_offset":{"type":"integer","minimum":0},"end_offset":{"type":"integer","minimum":0},"confidence":{"type":"number","minimum":0,"maximum":1}},"required":["local_id","type","value","context","start_offset","end_offset","confidence"]}},
        "relations":{"type":"array","maxItems":12,"items":{"type":"object","additionalProperties":False,"properties":{
            "subject_local_id":{"type":"string"},"predicate":{"type":"string","enum":sorted(VALID_PREDICATES)},"object_local_id":{"type":"string"},"evidence_text":{"type":"string"},"start_offset":{"type":"integer","minimum":0},"end_offset":{"type":"integer","minimum":0},"confidence":{"type":"number","minimum":0,"maximum":1},"negated":{"type":"boolean"},"hypothetical":{"type":"boolean"},"alleged":{"type":"boolean"},"event_time":{"type":["string","null"]}},"required":["subject_local_id","predicate","object_local_id","evidence_text","start_offset","end_offset","confidence","negated","hypothetical","alleged","event_time"]}},
        "events":{"type":"array","maxItems":8,"items":{"type":"object","additionalProperties":False,"properties":{
            "event_type":{"type":"string","enum":sorted(VALID_EVENTS)},"event_time":{"type":["string","null"]},"location_local_id":{"type":["string","null"]},"amount":{"type":["number","null"]},"currency":{"type":["string","null"]},"description":{"type":"string"},"confidence":{"type":"number","minimum":0,"maximum":1},"evidence_text":{"type":"string"},"start_offset":{"type":"integer","minimum":0},"end_offset":{"type":"integer","minimum":0},"participants":{"type":"array","items":{"type":"object","properties":{"entity_local_id":{"type":"string"},"role":{"type":"string"},"confidence":{"type":"number"}},"required":["entity_local_id","role","confidence"]}}},"required":["event_type","event_time","location_local_id","amount","currency","description","confidence","evidence_text","start_offset","end_offset","participants"]}},
        "coreferences":{"type":"array","maxItems":10,"items":{"type":"object","properties":{"reference":{"type":"string"},"target_local_id":{"type":"string"},"confidence":{"type":"number"}},"required":["reference","target_local_id","confidence"]}}
    },"required":["entities","relations","events","coreferences"]
}

SYSTEM_PROMPT = """You extract evidence, not conclusions. Return only the required JSON object.
All values and evidence text must be exact substrings of the supplied chunk. Character offsets are relative to chunk content.
Assign distinct local_id values ('e1', 'e2', 'e3'...) to each entity.
Relations are directed and require explicit factual support between two distinct entities. In relations, subject_local_id and object_local_id must match the distinct entity local_ids. Do not set subject and object to the same entity.
Do not extract table or CSV column headers as entities.
Set negated=true for denial/no-evidence language; such relations are retained only as negated claims, never positive edges.
Set hypothetical=true for conditional/speculative language and alleged=true for allegations. Generic roles are coreference references, not global entities.
If evidence supports no relation, return an empty relations array. Never describe guilt or protected characteristics."""

SOURCE_HINTS: dict[str, str] = {
    "fir": "Narrative FIR text. Extract persons (names), locations, vehicles, phones, and explicit relations between distinct individuals.",
    "cdr": "Call detail records. Extract callers, callees, phones, and tower locations. Do not extract column headers.",
    "financial": "Financial transaction records. Extract account holders, counterparties, transactions, and locations. Do not extract column headers.",
    "surveillance": "Surveillance log. Extract observed persons, companions, vehicles, and locations.",
    "court_judgment": "Judicial case text. Extract case parties, people, organizations, locations, and explicit relations between entities.",
}


class OllamaExtractor:
    name = "ollama"
    version = PROMPT_VERSION

    def __init__(self, settings: Settings): self.settings=settings

    def extract_entities(self, text: str, source_type: str) -> list[dict[str, Any]]:
        chunks=[]
        cursor=0
        for index, value in enumerate(self._chunks(text)):
            start=text.find(value,cursor); start=max(start,0); cursor=start+len(value)
            chunks.append({"id":f"chunk-{index:04d}","sequence":index,"start_character":start,"end_character":start+len(value),"text":value})
        bundle=self.extract_canonical({"source_type":source_type,"chunks":chunks})
        return [{"type":m.type,"value":m.value,"context":m.context,"confidence":m.confidence,"_chunk_id":m.chunk_id,"start_offset":m.start_offset,"end_offset":m.end_offset,"local_id":m.local_id,"extraction_method":m.extraction_method} for m in bundle.entities]

    def extract_canonical(self, document: dict[str, Any]) -> ExtractionBundle:
        all_entities=[]; all_relations=[]; all_events=[]; all_corefs=[]
        for chunk in document["chunks"][:max(1,self.settings.llm_max_chunks)]:
            content=str(chunk["text"]); chunk_id=str(chunk["id"]); base=int(chunk["start_character"])
            hint=SOURCE_HINTS.get(document.get("source_type"), "Extract key entities, explicit directed relations, events, and coreferences.")
            prompt=f"Source type: {document['source_type']}\nChunk ID: {chunk_id}\nHint: {hint}\nAssign distinct local_ids ('e1', 'e2', 'e3'...). In relations, subject_local_id and object_local_id must reference distinct entity local_ids.\nContent:\n{content}"
            raw=self._generate(prompt)
            try: data=self._validate_bundle(self._parse(raw))
            except ExtractionError:
                data=self._validate_bundle(self._parse(self._generate(prompt+"\nPrevious output was invalid. Return schema JSON only.")))
            local_map={}
            for idx, item in enumerate(data["entities"]):
                grounded=self._ground_item(item,content)
                if not grounded: continue
                rel_start,rel_end=grounded
                raw_local=str(item.get("local_id") or f"e{idx}")
                if raw_local==chunk_id or raw_local in local_map:
                    raw_local=f"e{idx}_{raw_local}"
                local=f"{chunk_id}:{raw_local}"
                local_map[item["local_id"]]=local
                local_map[raw_local]=local
                context_span=self._locate(str(item.get("context","")),content)
                context=(content[context_span[0]:context_span[1]] if context_span else content[max(0,rel_start-100):min(len(content),rel_end+100)])
                all_entities.append(ExtractedMention(local_id=local,type=item["type"],value=content[rel_start:rel_end],context=context[:600],start_offset=base+rel_start,end_offset=base+rel_end,confidence=item["confidence"],extraction_method="ollama_named_entity",chunk_id=chunk_id))
            for item in data["relations"]:
                if item["subject_local_id"] not in local_map or item["object_local_id"] not in local_map: continue
                sub_id=local_map[item["subject_local_id"]]
                obj_id=local_map[item["object_local_id"]]
                if sub_id==obj_id: continue
                evidence=self._locate(item["evidence_text"],content,item["start_offset"],item["end_offset"])
                if evidence is None: continue
                rel_start,rel_end=evidence
                all_relations.append(ExtractedRelation(subject_local_id=sub_id,predicate=item["predicate"],object_local_id=obj_id,evidence_text=content[rel_start:rel_end],start_offset=base+rel_start,end_offset=base+rel_end,confidence=item["confidence"],grounding_confidence=1,extraction_method="ollama_relation",chunk_id=chunk_id,negated=item["negated"],hypothetical=item["hypothetical"],alleged=item["alleged"],event_time=item["event_time"],model_name=self.settings.ollama_model,model_version="local",prompt_version=PROMPT_VERSION))
            for item in data["events"]:
                evidence=self._locate(item["evidence_text"],content,item["start_offset"],item["end_offset"])
                if evidence is None: continue
                participants=[EventParticipantInput(entity_local_id=local_map[p["entity_local_id"]],role=p["role"],confidence=p["confidence"]) for p in item["participants"] if p["entity_local_id"] in local_map]
                rel_start,rel_end=evidence
                all_events.append(ExtractedEvent(event_type=item["event_type"],event_time=item["event_time"],location_local_id=local_map.get(item["location_local_id"]),amount=item["amount"],currency=item["currency"],description=item["description"],confidence=item["confidence"],extraction_method="ollama_event",chunk_id=chunk_id,evidence_text=content[rel_start:rel_end],start_offset=base+rel_start,end_offset=base+rel_end,participants=participants))
            for item in data["coreferences"]:
                if item["target_local_id"] in local_map and item["reference"].casefold() in content.casefold():
                    all_corefs.append(CoreferenceInput(reference=item["reference"],target_local_id=local_map[item["target_local_id"]],confidence=item["confidence"],chunk_id=chunk_id))
        return ExtractionBundle(entities=all_entities,relations=all_relations,events=all_events,coreferences=all_corefs,extractor_name=f"ollama:{self.settings.ollama_model}",extractor_version=PROMPT_VERSION)

    def extract_candidate_relations(self,candidates:list[Any],mentions:list[ExtractedMention])->list[ExtractedRelation]:
        """Classify document-level pairs using combined adjacent/repeated evidence passages."""
        mention_by_id={m.local_id:m for m in mentions};results=[]
        ranked=sorted(candidates,key=lambda c:("explicit_reference" not in c.reasons,"adjacent_chunks" not in c.reasons,-len(c.passages)))[:6]
        for start in range(0,len(ranked),3):
            batch=ranked[start:start+3];payload=[];allowed={}
            for candidate in batch:
                left,right=mention_by_id.get(candidate.left_local_id),mention_by_id.get(candidate.right_local_id)
                if not left or not right:continue
                item={"left":{"local_id":left.local_id,"type":left.type,"value":left.value},"right":{"local_id":right.local_id,"type":right.type,"value":right.value},"candidate_reasons":candidate.reasons,"passages":candidate.passages};payload.append(item);allowed[frozenset((left.local_id,right.local_id))]=candidate
            if not payload:continue
            prompt="Document-level candidate relation classification. Use only the supplied candidate pairs and passages. Return empty entities/events/coreferences arrays and only explicitly supported directed relations; co-occurrence alone is no relation. Preserve the exact local IDs.\n"+json.dumps(payload,ensure_ascii=False)
            data=self._validate_bundle(self._parse(self._generate(prompt)))
            for item in data["relations"]:
                candidate=allowed.get(frozenset((item.get("subject_local_id"),item.get("object_local_id"))))
                if not candidate:continue
                located=None;chunk_id=""
                for passage in candidate.passages:
                    match=self._locate(str(item.get("evidence_text","")),str(passage["text"]),item.get("start_offset"),item.get("end_offset"))
                    if match is not None:
                        located=(int(passage["start_offset"])+match[0],int(passage["start_offset"])+match[1],str(passage["text"])[match[0]:match[1]]);chunk_id=str(passage["chunk_id"]);break
                if not located:continue
                results.append(ExtractedRelation(subject_local_id=item["subject_local_id"],predicate=item["predicate"],object_local_id=item["object_local_id"],evidence_text=located[2],start_offset=located[0],end_offset=located[1],confidence=max(0,min(1,float(item.get("confidence",.5)))),grounding_confidence=1,extraction_method="ollama_cross_chunk_relation",chunk_id=chunk_id,negated=bool(item.get("negated")),hypothetical=bool(item.get("hypothetical")),alleged=bool(item.get("alleged")),event_time=item.get("event_time"),model_name=self.settings.ollama_model,model_version="local",prompt_version=PROMPT_VERSION))
        return results

    def _generate(self,prompt:str)->str:
        payload=json.dumps({"model":self.settings.ollama_model,"system":SYSTEM_PROMPT,"prompt":prompt,"stream":False,"format":OUTPUT_FORMAT,"options":{"temperature":0,"num_ctx":self.settings.llm_num_ctx,"num_predict":self.settings.llm_num_predict}}).encode()
        request=urllib.request.Request(f"{self.settings.ollama_url}/api/generate",data=payload,headers={"Content-Type":"application/json"},method="POST")
        try:
            with urllib.request.urlopen(request,timeout=self.settings.llm_timeout) as response: body=json.loads(response.read().decode())
        except (TimeoutError,socket.timeout) as exc: raise ModelTimeoutError(f"Local model '{self.settings.ollama_model}' exceeded the {self.settings.llm_timeout:.0f}-second chunk timeout. Retry with a smaller chunk or increase TRACEPOINT_LLM_TIMEOUT.") from exc
        except urllib.error.HTTPError as exc: raise ExtractionError(f"Ollama rejected extraction ({exc.code}): {exc.read().decode(errors='replace')[:1000]}") from exc
        except (urllib.error.URLError,ConnectionError) as exc: raise ModelUnavailableError(f"Local Ollama is unavailable at {self.settings.ollama_url}. Start Ollama and ensure model '{self.settings.ollama_model}' is installed.") from exc
        except (json.JSONDecodeError,KeyError) as exc: raise ExtractionError("Ollama returned an invalid API response.") from exc
        raw=str(body.get("response",""))
        if self.settings.debug_llm: LOGGER.warning("Raw Ollama response: %s",raw)
        return raw

    @staticmethod
    def _parse(raw: str) -> Any:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            cleaned = re.sub(r"^.*?```(?:json)?|```.*$", "", raw.strip(), flags=re.I | re.S).strip()
            try:
                return json.loads(cleaned)
            except json.JSONDecodeError:
                pass
            first_char = cleaned.lstrip()[:1]
            if first_char in ("{", "["):
                for boundary in (r'",\s*$', r'"\s*$', r'\}\s*$', r'\},\s*$', r'\]\s*$', r'\]\}\s*$', r''):
                    trimmed = re.sub(boundary, "", cleaned).rstrip().rstrip(",")
                    for suffix in ("}", "]}", "}]}", "}}", '"}', '"}]}', '"]}}'):
                        try:
                            return json.loads(trimmed + suffix)
                        except json.JSONDecodeError:
                            pass
            for open_ch, close_ch in (("{", "}"), ("[", "]")):
                start = cleaned.find(open_ch)
                end = cleaned.rfind(close_ch)
                if start >= 0 and end > start:
                    try:
                        return json.loads(cleaned[start:end + 1])
                    except json.JSONDecodeError:
                        pass
        raise ExtractionError(f"Local model returned invalid JSON. Raw output: {raw[:2000]}")

    @staticmethod
    def _validate_bundle(data:Any)->dict[str,list[dict[str,Any]]]:
        if not isinstance(data,dict) or any(not isinstance(data.get(k),list) for k in ("entities","relations","events","coreferences")): raise ExtractionError("Local model JSON must contain entities, relations, events, and coreferences arrays.")
        for item in data["entities"]:
            if not isinstance(item,dict) or item.get("type") not in VALID_TYPES or not item.get("local_id") or not item.get("value"): raise ExtractionError("Invalid entity output.")
            item["confidence"]=max(0,min(1,float(item.get("confidence",.5))))
        for item in data["relations"]:
            if item.get("predicate") not in VALID_PREDICATES: raise ExtractionError("Invalid relation predicate.")
        for item in data["events"]:
            if item.get("event_type") not in VALID_EVENTS: raise ExtractionError("Invalid event type.")
        return data

    @staticmethod
    def _validate(data:Any)->list[dict[str,Any]]:
        if isinstance(data,dict) and isinstance(data.get("entities"),list): data=data["entities"]
        if not isinstance(data,list): raise ExtractionError("Local model JSON must be an array of entities.")
        result=[]
        for item in data:
            if not isinstance(item,dict) or item.get("type") not in VALID_TYPES or not str(item.get("value","")).strip(): raise ExtractionError("Invalid entity output.")
            result.append({"type":item["type"],"value":str(item["value"]).strip(),"context":str(item.get("context",""))[:500],"confidence":max(0,min(1,float(item.get("confidence",.5))))})
        return result

    @staticmethod
    def _locate(value:str,text:str,start:Any=None,end:Any=None)->tuple[int,int]|None:
        if value:
            pos=text.casefold().find(str(value).casefold())
            if pos>=0:return pos,pos+len(str(value))
        try:
            left,right=int(start),int(end)
            if 0<=left<right<=len(text):return left,right
        except (TypeError,ValueError):pass
        return None

    @classmethod
    def _ground_item(cls,item:dict[str,Any],text:str)->tuple[int,int]|None:
        generic={"appellant","respondent","accused","judge","court","he","she","the company","the said vehicle","the same number"}
        if str(item.get("value","")).strip().casefold() in generic:return None
        if item.get("type")=="organization" and re.search(r"\b(act|code|statute|section|constitution|rules?)\b",str(item["value"]),re.I):return None
        return cls._locate(str(item.get("value","")),text,item.get("start_offset"),item.get("end_offset"))

    @staticmethod
    def _grounded(entity:dict[str,Any],chunk:str)->bool:return OllamaExtractor._ground_item(entity,chunk) is not None

    def _chunks(self,text:str)->list[str]:
        size=max(1000,self.settings.llm_chunk_chars); return [text[i:i+size] for i in range(0,len(text),size)][:max(1,self.settings.llm_max_chunks)] or [text]


def extract_entities(text:str,source_type:str,settings:Settings|None=None)->list[dict[str,Any]]:
    return OllamaExtractor(settings or Settings.from_env()).extract_entities(text,source_type)

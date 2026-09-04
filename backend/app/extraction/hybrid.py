from __future__ import annotations

from typing import Any

from ..domain import ExtractionBundle
from ..relations.retrieval import EvidenceRetriever
from .deterministic import DeterministicExtractor


class HybridExtractor:
    name = "tracepoint-hybrid"
    version = "2.0.0"

    def __init__(self, named_extractor: Any | None = None):
        self.deterministic = DeterministicExtractor()
        self.named_extractor = named_extractor

    def extract_canonical(self, document: dict[str, Any]) -> ExtractionBundle:
        deterministic = self.deterministic.extract_canonical(document)
        bundles = [deterministic]
        # Clearly structured rows are authoritative and must not be rediscovered by an LLM.
        generated_fir = document.get("source_type") == "fir" and bool(document.get("chunks")) and str(document["chunks"][0].get("text", "")).lstrip().startswith("FIRST INFORMATION REPORT")
        structured = document.get("source_type") in {"cdr", "financial", "surveillance", "social"} or generated_fir
        if self.named_extractor is not None and not (structured and (deterministic.events or deterministic.relations)):
            bundles.append(self.named_extractor.extract_canonical(document))
        all_entities=[item for bundle in bundles for item in bundle.entities]
        winners = {}
        for item in all_entities:
            key=(item.type,item.start_offset,item.end_offset)
            if key not in winners or item.confidence > winners[key].confidence:winners[key]=item
        id_map={item.local_id:winners[(item.type,item.start_offset,item.end_offset)].local_id for item in all_entities}
        relations={};events=[];coreferences=[]
        for bundle in bundles:
            for relation in bundle.relations:
                remapped=relation.model_copy(update={"subject_local_id":id_map.get(relation.subject_local_id,relation.subject_local_id),"object_local_id":id_map.get(relation.object_local_id,relation.object_local_id)})
                key=(remapped.subject_local_id,remapped.predicate,remapped.object_local_id,remapped.start_offset,remapped.end_offset)
                if key not in relations or remapped.confidence>relations[key].confidence:relations[key]=remapped
            for event in bundle.events:
                participants=[p.model_copy(update={"entity_local_id":id_map.get(p.entity_local_id,p.entity_local_id)}) for p in event.participants]
                events.append(event.model_copy(update={"participants":participants,"location_local_id":id_map.get(event.location_local_id,event.location_local_id) if event.location_local_id else None}))
            coreferences.extend(c.model_copy(update={"target_local_id":id_map.get(c.target_local_id,c.target_local_id)}) for c in bundle.coreferences)
        if self.named_extractor is not None and not structured and hasattr(self.named_extractor,"extract_candidate_relations"):
            candidates=[c for c in EvidenceRetriever().candidates(document,list(winners.values())) if "adjacent_chunks" in c.reasons or "explicit_reference" in c.reasons]
            for relation in self.named_extractor.extract_candidate_relations(candidates,list(winners.values())):
                key=(relation.subject_local_id,relation.predicate,relation.object_local_id,relation.start_offset,relation.end_offset)
                if key not in relations or relation.confidence>relations[key].confidence:relations[key]=relation
        return ExtractionBundle(entities=list(winners.values()),relations=list(relations.values()),events=events,coreferences=coreferences,extractor_name=self.name,extractor_version=self.version)

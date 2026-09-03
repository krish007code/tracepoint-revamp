from __future__ import annotations

import re
from dataclasses import dataclass

from ..domain import ExtractedMention


@dataclass(frozen=True)
class CandidateEvidence:
    left_local_id:str
    right_local_id:str
    reasons:tuple[str,...]
    passages:tuple[dict,...]


class EvidenceRetriever:
    """Generate document-level candidate pairs without asserting a relationship."""
    def candidates(self,document:dict,mentions:list[ExtractedMention])->list[CandidateEvidence]:
        chunks={str(c["id"]):c for c in document["chunks"]};sequence={str(c["id"]):int(c["sequence"]) for c in document["chunks"]};pairs={}
        for index,left in enumerate(mentions):
            for right in mentions[index+1:]:
                if left.local_id==right.local_id:continue
                reasons=[]
                if left.chunk_id==right.chunk_id:reasons.append("same_chunk")
                if abs(sequence.get(left.chunk_id,0)-sequence.get(right.chunk_id,0))==1:reasons.append("adjacent_chunks")
                if self._same_sentence(document,left,right):reasons.insert(0,"same_sentence")
                if self._explicit_reference(left,right,chunks):reasons.append("explicit_reference")
                if not reasons:continue
                key=tuple(sorted((left.local_id,right.local_id)));passages=self._passages(chunks,left,right)
                pairs[key]=CandidateEvidence(key[0],key[1],tuple(dict.fromkeys(reasons)),tuple(passages))
        return list(pairs.values())

    @staticmethod
    def _same_sentence(document,left,right):
        if left.chunk_id!=right.chunk_id:return False
        chunk=next((c for c in document["chunks"] if c["id"]==left.chunk_id),None)
        if not chunk:return False
        base=int(chunk["start_character"]);a,b=sorted((left.start_offset-base,right.start_offset-base));between=str(chunk["text"])[a:b]
        return not re.search(r"[.!?]\s",between)

    @staticmethod
    def _explicit_reference(left,right,chunks):
        texts=" ".join(str(chunks[c]["text"]) for c in {left.chunk_id,right.chunk_id} if c in chunks)
        return bool(re.search(r"\b(same (?:phone|number)|said vehicle|the company|alias|also known as)\b",texts,re.I))

    @staticmethod
    def _passages(chunks,left,right):
        selected=[]
        for chunk_id in dict.fromkeys((left.chunk_id,right.chunk_id)):
            chunk=chunks.get(chunk_id)
            if chunk:
                base=int(chunk["start_character"]);text=str(chunk["text"]);local_mentions=[m for m in (left,right) if m.chunk_id==chunk_id]
                center=min((m.start_offset-base for m in local_mentions),default=0);start=max(0,center-175);end=min(len(text),center+425)
                selected.append({"chunk_id":chunk_id,"sequence":chunk["sequence"],"start_offset":base+start,"end_offset":base+end,"text":text[start:end],"mention_ids":[m.local_id for m in local_mentions]})
        return selected

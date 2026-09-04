from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass

from rapidfuzz.fuzz import ratio, token_set_ratio

from ..domain import ExtractedMention

STRONG_TYPES={"phone","email","account","vehicle","imei","imsi","ip_address","transaction","case"}


def normalize(entity_type:str,value:str)->str:
    value=value.strip()
    if entity_type=="phone": return re.sub(r"\D","",value)[-10:]
    if entity_type in {"vehicle","imei","imsi","account","transaction","case"}: return re.sub(r"[^A-Za-z0-9]","",value).upper()
    if entity_type=="email": return value.casefold()
    if entity_type=="ip_address": return value
    return re.sub(r"[^a-z0-9]","",value.casefold())


@dataclass(frozen=True)
class ResolutionDecision:
    entity_id:int
    confidence:float
    decision:str
    features:dict[str,float|str|bool]


class EntityResolver:
    def resolve(self,connection:sqlite3.Connection,mention:ExtractedMention,document_id:int)->ResolutionDecision:
        normalized=normalize(mention.type,mention.value)
        exact=connection.execute("SELECT id,resolution_confidence FROM entities WHERE type=? AND normalized_value=? ORDER BY resolution_confidence DESC,id LIMIT 1",(mention.type,normalized)).fetchone()
        if exact:
            seen_here=connection.execute("SELECT 1 FROM entity_mentions WHERE entity_id=? AND document_id=? LIMIT 1",(exact["id"],document_id)).fetchone()
            if mention.type != "person" or seen_here:
                return ResolutionDecision(exact["id"],float(exact["resolution_confidence"]),"SAME_ENTITY",{"exact_normalized":True,"strong_identifier":mention.type in STRONG_TYPES,"same_document":bool(seen_here),"score":1.0})
        alias=connection.execute("SELECT e.id,e.resolution_confidence,a.confidence alias_confidence FROM entity_aliases a JOIN entities e ON e.id=a.entity_id WHERE e.type=? AND a.normalized_alias=? AND a.review_status='confirmed' ORDER BY a.confidence DESC LIMIT 1",(mention.type,normalized)).fetchone()
        if alias:
            return ResolutionDecision(alias["id"],min(float(alias["resolution_confidence"]),float(alias["alias_confidence"])),"SAME_ENTITY",{"exact_alias":True,"score":.99})
        # Fuzzy resolution is meaningful only for human-readable names and
        # places. Identifiers and timestamps should be inserted directly after
        # exact/alias lookup; scanning every existing timestamp is quadratic.
        structured_exact = mention.extraction_method.startswith("structured_") and mention.type != "person"
        if structured_exact or mention.type not in {"person", "organization", "location"}:
            created=self._create(connection,mention,document_id,1.0,"unreviewed")
            return ResolutionDecision(created,1.0,"DIFFERENT_ENTITY",{"score":0.0,"new_entity":True})
        candidates=connection.execute("SELECT id,canonical_value,normalized_value FROM entities WHERE type=? ORDER BY id",(mention.type,)).fetchall()
        current_ids={r[0] for r in connection.execute("SELECT DISTINCT entity_id FROM entity_mentions WHERE document_id=?",(document_id,))}
        best=None
        for candidate in candidates:
            contexts=" ".join(r[0] for r in connection.execute("SELECT context FROM entity_mentions WHERE entity_id=? ORDER BY confidence DESC LIMIT 3",(candidate["id"],)))
            neighbors={r[0] for r in connection.execute("SELECT CASE WHEN subject_entity_id=? THEN object_entity_id ELSE subject_entity_id END FROM relations WHERE subject_entity_id=? OR object_entity_id=?",(candidate["id"],candidate["id"],candidate["id"]))}
            shared_ids=current_ids&neighbors
            shared_types={r[0] for r in connection.execute(f"SELECT type FROM entities WHERE id IN ({','.join('?' for _ in shared_ids)})",tuple(shared_ids))} if shared_ids else set()
            features=self.score(mention.value,candidate["canonical_value"],normalized,candidate["normalized_value"],mention.context,contexts,bool(shared_types&STRONG_TYPES),"location" in shared_types)
            if best is None or float(features["score"])>float(best[1]["score"]): best=(candidate,features)
        if best and float(best[1]["score"])>=.72 and mention.type in {"person","organization","location"}:
            created=self._create(connection,mention,document_id,.75,"uncertain"); a,b=sorted((int(best[0]["id"]),created))
            recommendation="SAME_ENTITY" if float(best[1]["score"])>=.92 else "UNCERTAIN"
            connection.execute("INSERT OR IGNORE INTO entity_merge_candidates(entity_a_id,entity_b_id,match_score,matching_features_json,recommendation,review_status) VALUES (?,?,?,?,?,'unreviewed')",(a,b,float(best[1]["score"]),json.dumps(best[1],sort_keys=True),recommendation))
            return ResolutionDecision(created,.75,"UNCERTAIN",best[1])
        created=self._create(connection,mention,document_id,1.0,"unreviewed")
        return ResolutionDecision(created,1.0,"DIFFERENT_ENTITY",{"score":0.0,"new_entity":True})

    @staticmethod
    def score(left:str,right:str,left_normalized:str|None=None,right_normalized:str|None=None,left_context:str="",right_context:str="",shared_identifier:bool=False,nearby_location:bool=False)->dict[str,float|str|bool]:
        ln=left_normalized or normalize("person",left); rn=right_normalized or normalize("person",right)
        text=ratio(ln,rn)/100; token=token_set_ratio(left.casefold(),right.casefold())/100
        left_tokens=set(re.findall(r"\w+",left.casefold())); right_tokens=set(re.findall(r"\w+",right.casefold()))
        shared=len(left_tokens&right_tokens)/max(1,len(left_tokens|right_tokens));base=.5*text+.35*token+.15*shared
        context=token_set_ratio(left_context.casefold(),right_context.casefold())/100 if left_context and right_context else 0
        phonetic=float(_soundex(left)==_soundex(right) and bool(_soundex(left)));score=min(1,.7*base+.1*phonetic+.1*context+.08*float(shared_identifier)+.02*float(nearby_location))
        return {"normalized_similarity":round(text,4),"token_similarity":round(token,4),"shared_token_ratio":round(shared,4),"phonetic_match":bool(phonetic),"context_similarity":round(context,4),"shared_strong_identifier":shared_identifier,"nearby_location":nearby_location,"score":round(score,4),"explanation":"70% lexical, 10% phonetic, 10% context, 8% shared strong identifier, 2% nearby location; exact identifiers are handled before this heuristic"}

    @staticmethod
    def _create(connection:sqlite3.Connection,mention:ExtractedMention,document_id:int,confidence:float,status:str)->int:
        cursor=connection.execute("INSERT INTO entities(type,value,canonical_value,normalized_value,first_seen_doc_id,resolution_confidence,review_status) VALUES (?,?,?,?,?,?,?)",(mention.type,mention.value,mention.value,normalize(mention.type,mention.value),document_id,confidence,status))
        return int(cursor.lastrowid)


def _soundex(value:str)->str:
    letters=re.sub(r"[^A-Za-z]","",value).upper()
    if not letters:return ""
    mapping={**dict.fromkeys("BFPV","1"),**dict.fromkeys("CGJKQSXZ","2"),**dict.fromkeys("DT","3"),"L":"4",**dict.fromkeys("MN","5"),"R":"6"}
    digits=[];previous=mapping.get(letters[0],"")
    for letter in letters[1:]:
        digit=mapping.get(letter,"")
        if digit and digit!=previous:digits.append(digit)
        previous=digit
    return (letters[0]+"".join(digits)+"000")[:4]


def merge_entities(connection:sqlite3.Connection,keep_id:int,remove_id:int)->None:
    keep=connection.execute("SELECT * FROM entities WHERE id=?",(keep_id,)).fetchone(); remove=connection.execute("SELECT * FROM entities WHERE id=?",(remove_id,)).fetchone()
    if not keep or not remove or keep["type"]!=remove["type"]: raise ValueError("Merge entities must exist and have the same type.")
    connection.execute("INSERT OR IGNORE INTO entity_aliases(entity_id,alias,normalized_alias,source_document_id,confidence,review_status) VALUES (?,?,?,?,1,'confirmed')",(keep_id,remove["canonical_value"],remove["normalized_value"],remove["first_seen_doc_id"]))
    connection.execute("UPDATE OR IGNORE entity_mentions SET entity_id=? WHERE entity_id=?",(keep_id,remove_id)); connection.execute("DELETE FROM entity_mentions WHERE entity_id=?",(remove_id,))
    connection.execute("UPDATE relations SET subject_entity_id=? WHERE subject_entity_id=?",(keep_id,remove_id)); connection.execute("UPDATE relations SET object_entity_id=? WHERE object_entity_id=?",(keep_id,remove_id))
    connection.execute("UPDATE OR IGNORE event_participants SET entity_id=? WHERE entity_id=?",(keep_id,remove_id)); connection.execute("DELETE FROM event_participants WHERE entity_id=?",(remove_id,))
    connection.execute("UPDATE events SET location_entity_id=? WHERE location_entity_id=?",(keep_id,remove_id))
    connection.execute("UPDATE OR IGNORE alert_entities SET entity_id=? WHERE entity_id=?",(keep_id,remove_id)); connection.execute("DELETE FROM alert_entities WHERE entity_id=?",(remove_id,))
    connection.execute("DELETE FROM entity_merge_candidates WHERE entity_a_id=? OR entity_b_id=?",(remove_id,remove_id)); connection.execute("DELETE FROM entities WHERE id=?",(remove_id,))
    connection.execute("UPDATE entities SET review_status='confirmed',updated_at=CURRENT_TIMESTAMP WHERE id=?",(keep_id,))

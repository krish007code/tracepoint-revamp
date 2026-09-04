import json
import sqlite3
from pathlib import Path

from app.analytics import communities, influence_metrics
from app.audit import AuditLedger
from app.canonical import build_canonical
from app.database import Database
from app.domain import CoreferenceInput, ExtractionBundle, ExtractedEvent, ExtractedMention, ExtractedRelation, EventParticipantInput, GraphFilters
from app.extraction import HybridExtractor
from app.extraction.deterministic import DeterministicExtractor
from app.graph.service import build_graph, build_multidigraph
from app.patterns import PatternEngine
from app.patterns.engine import run_isolation_forest
from app.processing import DocumentProcessor
from app.relations.retrieval import EvidenceRetriever
from app.resolution import EntityResolver


def mention(local_id,value,kind,start,chunk="c1",confidence=.95):
    return ExtractedMention(local_id=local_id,type=kind,value=value,context=value,start_offset=start,end_offset=start+len(value),confidence=confidence,extraction_method="fake",chunk_id=chunk)


class BundleExtractor:
    name="fixture";version="1"
    def __init__(self,bundle):self.bundle=bundle
    def extract_canonical(self,_):return self.bundle


def document(connection,text="evidence"):
    return connection.execute("INSERT INTO documents(filename,source_type,raw_text) VALUES ('fixture.txt','other',?)",(text,)).lastrowid


def test_multiple_mentions_offsets_and_no_clique(tmp_path:Path):
    db=Database(tmp_path/"multiple.db");db.initialize()
    bundle=ExtractionBundle(entities=[mention("a1","Asha Rao","person",0,"one"),mention("a2","Asha Rao","person",40,"two"),mention("p","9876543210","phone",60,"two")],extractor_name="fixture",extractor_version="1")
    with db.connect() as con:
        doc=document(con);DocumentProcessor(BundleExtractor(bundle),AuditLedger()).process(con,doc,{},"other")
        assert con.execute("SELECT COUNT(*) FROM entity_mentions").fetchone()[0]==3
        assert con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]==2
        assert con.execute("SELECT COUNT(*) FROM relations").fetchone()[0]==0


def test_named_alias_and_generic_coreference_resolve_without_global_role_entity(tmp_path:Path):
    db=Database(tmp_path/"alias.db");db.initialize()
    bundle=ExtractionBundle(entities=[mention("full","Ramesh Kumar","person",0,"c1"),mention("short","Ramesh","person",80,"c2"),mention("role","the accused","person",120,"c3")],coreferences=[CoreferenceInput(reference="Ramesh",target_local_id="full",confidence=.96,chunk_id="c2"),CoreferenceInput(reference="the accused",target_local_id="full",confidence=.9,chunk_id="c3")],extractor_name="fixture",extractor_version="1")
    with db.connect() as con:
        doc=document(con);DocumentProcessor(BundleExtractor(bundle),AuditLedger()).process(con,doc,{},"other")
        assert con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]==1
        assert con.execute("SELECT COUNT(*) FROM entity_mentions").fetchone()[0]==3
        aliases=[r[0] for r in con.execute("SELECT alias FROM entity_aliases")];assert aliases==["Ramesh"]


def test_directed_negated_relation_and_confidence_components(tmp_path:Path):
    db=Database(tmp_path/"relation.db");db.initialize();text="There is no evidence that Asha called Meera."
    relation=ExtractedRelation(subject_local_id="a",predicate="called",object_local_id="b",evidence_text=text,start_offset=0,end_offset=len(text),confidence=.8,grounding_confidence=.9,extraction_method="fake",chunk_id="far-2",negated=True)
    bundle=ExtractionBundle(entities=[mention("a","Asha","person",26,"far-1",.9),mention("b","Meera","person",38,"far-2",.95)],relations=[relation],extractor_name="fixture",extractor_version="1")
    with db.connect() as con:
        doc=document(con,text);DocumentProcessor(BundleExtractor(bundle),AuditLedger(),.75,.98).process(con,doc,{},"other")
        row=con.execute("SELECT * FROM relations").fetchone();assert row["subject_entity_id"]!=row["object_entity_id"] and row["negated"]==1
        assert abs(row["confidence"]-(.8*1*.9*.75))<1e-6
        assert json.loads(row["confidence_components_json"])["evidence_grounding_confidence"]==.9
        assert build_graph(con,GraphFilters())["edges"]==[]
        assert len(build_graph(con,GraphFilters(include_rejected=True))["edges"])==1


def test_non_adjacent_relation_and_multiple_evidence_documents(tmp_path:Path):
    db=Database(tmp_path/"evidence.db");db.initialize()
    with db.connect() as con:
        for suffix in ("one","two"):
            text=f"9876543210 contacted 9811111111 source {suffix}"
            bundle=ExtractionBundle(entities=[mention(f"a-{suffix}","9876543210","phone",0,"chunk-1"),mention(f"p-{suffix}","9811111111","phone",21,"chunk-9")],relations=[ExtractedRelation(subject_local_id=f"a-{suffix}",predicate="contacted",object_local_id=f"p-{suffix}",evidence_text=text,start_offset=0,end_offset=len(text),confidence=.9,extraction_method="cross_chunk_fixture",chunk_id="combined-1-9")],extractor_name="fixture",extractor_version="1")
            doc=document(con,text);DocumentProcessor(BundleExtractor(bundle),AuditLedger()).process(con,doc,{},"other")
        assert con.execute("SELECT COUNT(*) FROM relations").fetchone()[0]==1
        assert con.execute("SELECT COUNT(*) FROM relation_evidence").fetchone()[0]==2


def test_candidate_retrieval_covers_adjacent_chunks_without_asserting_relation():
    doc=build_canonical(1,"case.txt","other","Asha was observed with the same phone. "+("x"*220)+" 9876543210 was later seized.",240,40).model_dump(mode="json")
    first=mention("a","Asha","person",0,doc["chunks"][0]["id"]);last_chunk=doc["chunks"][-1];phone_start=last_chunk["start_character"]+last_chunk["text"].find("9876543210")
    second=mention("p","9876543210","phone",phone_start,last_chunk["id"])
    candidates=EvidenceRetriever().candidates(doc,[first,second])
    assert candidates and ("adjacent_chunks" in candidates[0].reasons or "explicit_reference" in candidates[0].reasons)
    assert len(candidates[0].passages)>=1


def test_entity_registry_links_phone_relation_and_later_call_event(tmp_path:Path):
    db=Database(tmp_path/"cross-event.db");db.initialize()
    bundle=ExtractionBundle(entities=[mention("person","Asha Rao","person",0,"chunk-1"),mention("phone-a","9876543210","phone",20,"chunk-1"),mention("phone-b","9876543210","phone",220,"chunk-9"),mention("callee","9811111111","phone",240,"chunk-9")],relations=[ExtractedRelation(subject_local_id="person",predicate="uses",object_local_id="phone-a",evidence_text="Asha Rao uses 9876543210",start_offset=0,end_offset=24,confidence=.95,extraction_method="fake",chunk_id="chunk-1")],events=[ExtractedEvent(event_type="call",event_time="2026-01-01T10:00:00",description="Call",confidence=.98,extraction_method="fake",chunk_id="chunk-9",evidence_text="9876543210 called 9811111111",start_offset=220,end_offset=250,participants=[EventParticipantInput(entity_local_id="phone-b",role="caller",confidence=.98),EventParticipantInput(entity_local_id="callee",role="callee",confidence=.98)])],extractor_name="fixture",extractor_version="1")
    with db.connect() as con:
        doc=document(con);DocumentProcessor(BundleExtractor(bundle),AuditLedger()).process(con,doc,{},"other")
        phone_id=con.execute("SELECT id FROM entities WHERE canonical_value='9876543210'").fetchone()[0]
        assert con.execute("SELECT COUNT(*) FROM entity_mentions WHERE entity_id=?",(phone_id,)).fetchone()[0]==2
        assert con.execute("SELECT COUNT(*) FROM event_participants WHERE entity_id=? AND role='caller'",(phone_id,)).fetchone()[0]==1
        graph=build_graph(con,GraphFilters(include_events=True));assert any(n["node_kind"]=="event" for n in graph["nodes"])


def test_structured_cdr_creates_call_event_and_relation():
    raw="caller,callee,timestamp,duration,tower_location,imei,imsi\n9876543210,9811111111,2026-01-01T10:00:00,60,Delhi,123456789012345,404123456789012"
    canonical=build_canonical(1,"calls.csv","cdr",raw,2000).model_dump(mode="json")
    bundle=DeterministicExtractor().extract_canonical(canonical)
    assert [e.event_type for e in bundle.events]==["call"]
    assert [r.predicate for r in bundle.relations]==["contacted"]
    assert {p.role for p in bundle.events[0].participants}=={"caller","callee"}


def test_structured_financial_tsv_is_parsed_without_llm():
    raw="sender_account\treceiver_account\tamount\tcurrency\ttimestamp\ttransaction_reference\nACC001\tACC002\t85000\tINR\t2026-01-01T12:00:00\tTXN-7788"
    bundle=DeterministicExtractor().extract_canonical(build_canonical(1,"money.tsv","financial",raw,2000).model_dump(mode="json"))
    assert bundle.events[0].event_type=="transaction" and bundle.events[0].amount==85000
    assert bundle.relations[0].predicate=="transferred_money_to"
    assert {e.type for e in bundle.entities}>={"account","transaction"}


def test_non_fuzzy_types_do_not_scan_candidates(tmp_path:Path):
    db=Database(tmp_path/"non-fuzzy.db");db.initialize()
    with db.connect() as con:
        doc=document(con)
        resolver=EntityResolver()
        first=mention("d1","2026-01-01T10:00:00","date_time",0)
        second=mention("d2","2026-01-01T10:01:00","date_time",30)
        assert resolver.resolve(con,first,doc).decision=="DIFFERENT_ENTITY"
        assert resolver.resolve(con,second,doc).decision=="DIFFERENT_ENTITY"


def test_exact_non_person_entity_is_reused_across_documents(tmp_path:Path):
    db=Database(tmp_path/"exact-location.db");db.initialize();resolver=EntityResolver()
    with db.connect() as con:
        first=resolver.resolve(con,mention("l1","Nagina","location",0),document(con,"a"))
        second=resolver.resolve(con,mention("l2","Nagina","location",0),document(con,"b"))
        assert second.decision=="SAME_ENTITY" and second.entity_id==first.entity_id


def test_new_structured_location_skips_fuzzy_resolution(tmp_path:Path):
    db=Database(tmp_path/"structured-location.db");db.initialize();resolver=EntityResolver()
    with db.connect() as con:
        doc_id=document(con)
        item=mention("tower","TWR-IND-20","location",0)
        item=item.model_copy(update={"extraction_method":"structured_cdr_parser"})
        decision=resolver.resolve(con,item,doc_id)
        assert decision.decision=="DIFFERENT_ENTITY" and decision.features["new_entity"] is True


def test_generated_dataset_column_names_are_parsed_deterministically():
    cdr="call_id,caller_id,caller_phone,callee_id,callee_phone,timestamp,duration_sec,cell_tower_id,call_type\nC1,P1,+919876543210,P2,+919811111111,2026-01-01T10:00:00,60,TWR-1,voice"
    cdr_bundle=DeterministicExtractor().extract_canonical(build_canonical(1,"cdr-case.csv","cdr",cdr,2000).model_dump(mode="json"))
    assert len(cdr_bundle.events)==1 and cdr_bundle.relations[0].predicate=="contacted"

    financial="txn_id,entity_id,account_number,ifsc,timestamp,amount_inr,txn_type,counterparty_account\nT1,P1,ACC001,IFSC1,2026-01-01T12:00:00,85000,debit,ACC002"
    financial_bundle=DeterministicExtractor().extract_canonical(build_canonical(2,"financial-record-case.csv","financial",financial,2000).model_dump(mode="json"))
    assert financial_bundle.events[0].amount==85000 and financial_bundle.relations[0].predicate=="transferred_money_to"

    social="post_id,entity_id,handle,timestamp,platform,post_text\nS1,P1,@asha,2026-01-01T13:00:00,X,Test post"
    social_bundle=DeterministicExtractor().extract_canonical(build_canonical(3,"social-record-case.csv","social",social,2000).model_dump(mode="json"))
    assert social_bundle.events[0].event_type=="message"
    assert any(entity.type=="social_handle" for entity in social_bundle.entities)


def test_generated_fir_is_parsed_without_named_model():
    raw="""FIRST INFORMATION REPORT
FIR No(s): 149 of 2023, 150 of 2023
Police Station: Nagina, District: Nuh, Haryana
Date of Incident: 2023-07-31
Date of FIR: 2023-08-01
Sections: 120B IPC

Named Accused: Mamman Khan
Total Accused (approx): 1

Summary of Offence:
The accused allegedly participated in communal violence.
"""
    canonical=build_canonical(4,"fir-case.txt","fir",raw,2000).model_dump(mode="json")
    class MustNotRun:
        def extract_canonical(self,_):raise AssertionError("named model should not run")
    bundle=HybridExtractor(MustNotRun()).extract_canonical(canonical)
    assert bundle.events[0].event_type=="incident"
    assert {entity.type for entity in bundle.entities}>={"person","case","location","date_time"}
    assert len(bundle.relations)==2


def test_hybrid_dedup_remaps_relation_local_ids():
    text="Asha uses 9876543210"
    canonical=build_canonical(1,"case.txt","other",text,2000).model_dump(mode="json");chunk=canonical["chunks"][0]
    named=ExtractionBundle(entities=[mention("named-person","Asha","person",0,chunk["id"],.95),mention("named-phone","9876543210","phone",10,chunk["id"],.8)],relations=[ExtractedRelation(subject_local_id="named-person",predicate="uses",object_local_id="named-phone",evidence_text=text,start_offset=0,end_offset=len(text),confidence=.9,extraction_method="named",chunk_id=chunk["id"])],extractor_name="named",extractor_version="1")
    class Named:
        def extract_canonical(self,_):return named
    bundle=HybridExtractor(Named()).extract_canonical(canonical)
    ids={e.local_id for e in bundle.entities};assert bundle.relations[0].subject_local_id in ids and bundle.relations[0].object_local_id in ids


def test_ambiguous_person_names_create_merge_candidate(tmp_path:Path):
    db=Database(tmp_path/"merge.db");db.initialize()
    with db.connect() as con:
        for value in ("Ramesh Kumar","Ramesh Kumer"):
            bundle=ExtractionBundle(entities=[mention(value,value,"person",0)],extractor_name="fixture",extractor_version="1")
            doc=document(con,value);DocumentProcessor(BundleExtractor(bundle),AuditLedger()).process(con,doc,{},"other")
        candidate=con.execute("SELECT * FROM entity_merge_candidates").fetchone()
        assert candidate and candidate["recommendation"] in {"SAME_ENTITY","UNCERTAIN"}
        assert con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]==2


def test_graph_is_multidigraph_and_filters(tmp_path:Path):
    db=Database(tmp_path/"graph.db");db.initialize()
    relations=[ExtractedRelation(subject_local_id="a",predicate=p,object_local_id="b",evidence_text="Asha called Meera",start_offset=0,end_offset=17,confidence=c,extraction_method="fake",chunk_id="c") for p,c in (("called",.9),("messaged",.6))]
    bundle=ExtractionBundle(entities=[mention("a","Asha","person",0),mention("b","Meera","person",12)],relations=relations,extractor_name="fixture",extractor_version="1")
    with db.connect() as con:
        doc=document(con);DocumentProcessor(BundleExtractor(bundle),AuditLedger()).process(con,doc,{},"other")
        assert build_multidigraph(con).number_of_edges()==2
        filtered=build_graph(con,GraphFilters(predicates=["called"],min_confidence=.5));assert len(filtered["edges"])==1 and filtered["edges"][0]["predicate"]=="called"
        assert influence_metrics(con)["items"] and communities(con)


def test_circular_transfer_pattern_and_isolation_guard(tmp_path:Path):
    db=Database(tmp_path/"patterns.db");db.initialize()
    with db.connect() as con:
        doc=document(con)
        ids=[]
        for value in ("A1","A2","A3"):
            ids.append(con.execute("INSERT INTO entities(type,value,canonical_value,normalized_value,first_seen_doc_id) VALUES ('account',?,?,?,?)",(value,value,value,doc)).lastrowid)
        for index,(left,right) in enumerate(((0,1),(1,2),(2,0))):
            event=con.execute("INSERT INTO events(event_type,amount,currency,description,confidence,review_status,extraction_method,source_document_id) VALUES ('transaction',1000,'INR','fixture',.99,'unreviewed','fixture',?)",(doc,)).lastrowid
            con.execute("INSERT INTO event_participants VALUES (?,?, 'sender',.99)",(event,ids[left]));con.execute("INSERT INTO event_participants VALUES (?,?, 'receiver',.99)",(event,ids[right]))
        alert_ids=PatternEngine().run(con);assert alert_ids
        alert=con.execute("SELECT alert_type FROM alerts WHERE alert_type='circular_financial_transfers'").fetchone();assert alert
        guarded=run_isolation_forest(con,True,100,.05);assert guarded["status"]=="disabled" and "insufficient" in guarded["reason"]


def test_remaining_deterministic_pattern_families(tmp_path:Path):
    db=Database(tmp_path/"all-patterns.db");db.initialize()
    with db.connect() as con:
        doc=document(con)
        def entity(value,kind):return con.execute("INSERT INTO entities(type,value,canonical_value,normalized_value,first_seen_doc_id) VALUES (?,?,?,?,?)",(kind,value,value,value.casefold(),doc)).lastrowid
        def relation(left,predicate,right,time=None):
            return con.execute("""INSERT INTO relations(subject_entity_id,predicate,object_entity_id,confidence,extraction_confidence,entity_resolution_confidence,evidence_grounding_confidence,source_reliability_factor,confidence_components_json,extraction_method,event_time) VALUES (?,?,?,.9,.9,1,1,1,'{}','fixture',?)""",(left,predicate,right,time)).lastrowid
        def event(kind,time,parts,location=None,amount=None):
            eid=con.execute("INSERT INTO events(event_type,event_time,location_entity_id,amount,currency,description,confidence,review_status,extraction_method,source_document_id) VALUES (?,?,?,?, 'INR','fixture',.9,'unreviewed','fixture',?)",(kind,time,location,amount,doc)).lastrowid
            for participant,role in parts:con.execute("INSERT INTO event_participants VALUES (?,?,?,.9)",(eid,participant,role))
            return eid
        people=[entity(f"P{i}","person") for i in range(4)];phone=entity("9876543210","phone")
        for person in people[:3]:relation(person,"uses",phone)
        device=entity("DEVICE-X","device");sims=[entity(f"40400000000000{i}","imsi") for i in range(3)]
        for sim in sims:relation(sim,"uses",device)
        personal_devices=[entity(f"IMEI0000000000{i}","imei") for i in range(3)]
        for index,item in enumerate(personal_devices):relation(people[0],"uses",item,f"2026-01-10T0{index}:00:00")
        event("call","2026-01-01T10:00:00",[(people[0],"caller"),(people[1],"callee")])
        for minute in range(5):event("call",f"2026-01-10T10:0{minute}:00",[(people[0],"caller"),(people[1],"callee")])
        event("incident","2026-01-10T10:10:00",[(people[0],"participant")])
        loc1,loc2=entity("North","location"),entity("South","location")
        event("observation","2026-01-11T10:00:00",[(people[0],"observed_person")],loc1);event("observation","2026-01-11T10:10:00",[(people[0],"observed_person")],loc2)
        accounts=[entity(f"ACC{i}","account") for i in range(5)]
        for left,right in ((0,2),(1,2),(2,3),(2,4)):event("transaction","2026-01-12T10:00:00",[(accounts[left],"sender"),(accounts[right],"receiver")],amount=1000)
        PatternEngine(contact_threshold=5,shared_threshold=3).run(con)
        found={r[0] for r in con.execute("SELECT alert_type FROM alerts")}
        expected={"unusually_frequent_repeated_contact","communication_burst_after_inactivity","one_phone_several_identities","one_device_many_sims","transaction_fan_in_fan_out","repeated_amount_near_threshold","unlikely_travel","communication_near_event","rapid_sim_device_identity_change"}
        assert expected<=found


def test_legacy_migration_preserves_data(tmp_path:Path):
    path=tmp_path/"legacy.db";con=sqlite3.connect(path)
    con.executescript("""CREATE TABLE documents(id INTEGER PRIMARY KEY,filename TEXT,source_type TEXT,raw_text TEXT,uploaded_at TEXT DEFAULT CURRENT_TIMESTAMP,processing_status TEXT DEFAULT 'done');
    INSERT INTO documents(id,filename,source_type,raw_text) VALUES (1,'old.fir','fir','A B');
    CREATE TABLE entities(id INTEGER PRIMARY KEY,type TEXT,value TEXT,normalized_value TEXT,first_seen_doc_id INTEGER,created_at TEXT DEFAULT CURRENT_TIMESTAMP);
    INSERT INTO entities VALUES (1,'person','A','a',1,CURRENT_TIMESTAMP),(2,'person','B','b',1,CURRENT_TIMESTAMP);
    CREATE TABLE entity_mentions(id INTEGER PRIMARY KEY,entity_id INTEGER,document_id INTEGER,context TEXT,confidence REAL);INSERT INTO entity_mentions VALUES (1,1,1,'A B',.9),(2,2,1,'A B',.9);
    CREATE TABLE relationships(id INTEGER PRIMARY KEY,entity_a_id INTEGER,entity_b_id INTEGER,relationship_type TEXT,source_doc_id INTEGER,confidence REAL,created_at TEXT DEFAULT CURRENT_TIMESTAMP);INSERT INTO relationships(id,entity_a_id,entity_b_id,relationship_type,source_doc_id,confidence) VALUES (1,1,2,'person_person_co_mention',1,.8);""");con.commit();con.close()
    Database(path).initialize()
    with Database(path).connect() as con:
        row=con.execute("SELECT predicate,extraction_method,review_status FROM relations").fetchone();assert tuple(row)==("mentioned_with","legacy_chunk_co_mention","unreviewed")
        assert con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]==2

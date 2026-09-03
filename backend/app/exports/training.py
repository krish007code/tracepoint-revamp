from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path


def _write(path:Path,rows:list[dict])->None:
    path.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows),encoding="utf-8")


def export_training_datasets(connection:sqlite3.Connection,output_dir:Path)->dict[str,int]:
    """Export reviewed records with document/case grouping; predictions never become gold."""
    output_dir.mkdir(parents=True,exist_ok=True);counts={}
    ner=[]
    for row in connection.execute("""SELECT m.*,e.type,d.filename,d.content_sha256 FROM entity_mentions m JOIN entities e ON e.id=m.entity_id JOIN documents d ON d.id=m.document_id WHERE e.review_status='confirmed'"""):
        ner.append({"text":row["context"],"spans":[{"start":row["start_offset"],"end":row["end_offset"],"label":row["type"],"value":row["raw_value"]}],"provenance":{"document_id":row["document_id"],"case_group":row["document_id"],"filename":row["filename"],"content_sha256":row["content_sha256"],"chunk_id":row["chunk_id"]},"reviewed":True})
    _write(output_dir/"ner.jsonl",ner);counts["ner"]=len(ner)
    pairs=[]
    for row in connection.execute("SELECT * FROM entity_merge_decisions"):
        pairs.append({"entity_a_id":row["entity_a_id"],"entity_b_id":row["entity_b_id"],"entity_a_value":row["entity_a_value"],"entity_b_value":row["entity_b_value"],"label":row["decision"],"features":json.loads(row["matching_features_json"]),"provenance":{"document_ids":[row["document_a_id"],row["document_b_id"]],"case_groups":[row["document_a_id"],row["document_b_id"]]},"reviewed":True})
    _write(output_dir/"entity_pairs.jsonl",pairs);counts["entity_pairs"]=len(pairs)
    relations=[]
    for row in connection.execute("""SELECT r.*,GROUP_CONCAT(DISTINCT ev.document_id) documents FROM relations r JOIN relation_evidence ev ON ev.relation_id=r.id WHERE r.review_status IN ('confirmed','rejected') GROUP BY r.id"""):
        relations.append({"subject_entity_id":row["subject_entity_id"],"predicate":row["predicate"] if row["review_status"]=="confirmed" else "NO_RELATION","object_entity_id":row["object_entity_id"],"negated":bool(row["negated"]),"direction":"subject_to_object","evidence":[dict(e) for e in connection.execute("SELECT document_id,chunk_id,evidence_text,start_offset,end_offset FROM relation_evidence WHERE relation_id=?",(row["id"],))],"provenance":{"document_ids":[int(x) for x in row["documents"].split(",")],"case_groups":[int(x) for x in row["documents"].split(",")]},"reviewed":True})
    _write(output_dir/"relations.jsonl",relations);counts["relations"]=len(relations)
    links=[{"source":r["subject_entity_id"],"target":r["object_entity_id"],"predicate":r["predicate"],"event_time":r["event_time"],"provenance":{"relation_id":r["id"],"case_group":e[0] if (e:=connection.execute("SELECT document_id FROM relation_evidence WHERE relation_id=? LIMIT 1",(r["id"],)).fetchone()) else None},"reviewed":True} for r in connection.execute("SELECT * FROM relations WHERE review_status='confirmed' AND information_status!='predicted'")]
    _write(output_dir/"link_prediction.jsonl",links);counts["link_prediction"]=len(links)
    alerts=[{"alert_id":r["id"],"alert_type":r["alert_type"],"label":r["review_status"],"features":json.loads(r["supporting_features_json"]),"provenance":{"event_ids":[x[0] for x in connection.execute("SELECT event_id FROM alert_events WHERE alert_id=?",(r["id"],))]},"reviewed":True} for r in connection.execute("SELECT * FROM alerts WHERE review_status IN ('confirmed','rejected')")]
    _write(output_dir/"alerts.jsonl",alerts);counts["alerts"]=len(alerts)
    return counts


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Export reviewed Trace Point training datasets without case leakage");parser.add_argument("--db",type=Path,required=True);parser.add_argument("--out",type=Path,required=True);args=parser.parse_args();con=sqlite3.connect(args.db);con.row_factory=sqlite3.Row
    try:print(json.dumps(export_training_datasets(con,args.out),indent=2))
    finally:con.close()

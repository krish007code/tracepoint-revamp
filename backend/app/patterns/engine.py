from __future__ import annotations

import json
import sqlite3
from collections import Counter,defaultdict
from datetime import datetime,timedelta

import networkx as nx


def _dt(value:str|None):
    if not value:return None
    try:return datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError:return None


class PatternEngine:
    version="rules-v1"
    def __init__(self,contact_threshold:int=5,shared_threshold:int=3,amount_thresholds:list[float]|None=None):self.contact_threshold=contact_threshold;self.shared_threshold=shared_threshold;self.amount_thresholds=amount_thresholds or [50000,100000]

    def run(self,connection:sqlite3.Connection)->list[int]:
        alerts=[]
        calls=self._events(connection,"call");transactions=self._events(connection,"transaction")
        alerts+=self._contact_rules(connection,calls);alerts+=self._shared_identifier_rules(connection);alerts+=self._financial_rules(connection,transactions);alerts+=self._travel_rules(connection);alerts+=self._bridge_rules(connection);alerts+=self._event_proximity_rules(connection,calls);alerts+=self._rapid_identity_rules(connection)
        return alerts

    @staticmethod
    def _events(connection,event_type):
        rows=connection.execute("SELECT * FROM events WHERE event_type=? AND review_status!='rejected' ORDER BY event_time",(event_type,)).fetchall();result=[]
        for row in rows:
            participants=[dict(x) for x in connection.execute("SELECT * FROM event_participants WHERE event_id=?",(row["id"],))];result.append((dict(row),participants))
        return result

    def _add(self,connection,alert_type,severity,score,title,explanation,features,entity_ids=(),event_ids=()):
        fingerprint=json.dumps({"type":alert_type,"entities":sorted(set(entity_ids)),"events":sorted(set(event_ids)),"features":features},sort_keys=True,default=str)
        existing=connection.execute("SELECT id FROM alerts WHERE alert_type=? AND supporting_features_json=?",(alert_type,fingerprint)).fetchone()
        if existing:return int(existing["id"])
        times=[]
        for event_id in set(event_ids):
            row=connection.execute("SELECT event_time FROM events WHERE id=?",(event_id,)).fetchone()
            if row and row[0]:times.append(row[0])
        cursor=connection.execute("INSERT INTO alerts(alert_type,severity,score,title,explanation,supporting_features_json,review_status,confidence,time_window_start,time_window_end,model_name,model_version) VALUES (?,?,?,?,?,?,'unreviewed',?,?,?,'deterministic-pattern-engine',?)",(alert_type,severity,score,title,explanation,fingerprint,min(.99,score),min(times) if times else None,max(times) if times else None,self.version));alert_id=int(cursor.lastrowid)
        for entity_id in set(entity_ids):connection.execute("INSERT OR IGNORE INTO alert_entities VALUES (?,?)",(alert_id,entity_id))
        for event_id in set(event_ids):connection.execute("INSERT OR IGNORE INTO alert_events VALUES (?,?)",(alert_id,event_id))
        return alert_id

    def _contact_rules(self,connection,calls):
        grouped=defaultdict(list)
        for event,participants in calls:
            ids=sorted(p["entity_id"] for p in participants if p["role"] in {"caller","callee"})
            if len(ids)==2:grouped[tuple(ids)].append(event)
        alerts=[]
        for pair,events in grouped.items():
            if len(events)>=self.contact_threshold:alerts.append(self._add(connection,"unusually_frequent_repeated_contact","medium",min(.95,len(events)/(self.contact_threshold*2)),"Repeated contact frequency","The same pair appears in more call events than the configured review threshold.",{"count":len(events),"threshold":self.contact_threshold},pair,[e["id"] for e in events]))
            times=[(_dt(e["event_time"]),e) for e in events];times=[x for x in times if x[0]]
            for i in range(1,len(times)):
                previous=times[i-1][0];window=[e for time,e in times[i:] if time-times[i][0]<=timedelta(hours=1)]
                if times[i][0]-previous>=timedelta(days=7) and len(window)>=self.contact_threshold:
                    alerts.append(self._add(connection,"communication_burst_after_inactivity","high",.85,"Communication burst after inactivity","A burst of calls followed at least seven days without a recorded call for this pair.",{"inactivity_days":(times[i][0]-previous).days,"window_hours":1,"count":len(window),"threshold":self.contact_threshold},pair,[e["id"] for e in window]));break
        return alerts

    def _shared_identifier_rules(self,connection):
        alerts=[]
        for target_type,alert_type,title in (("phone","one_phone_several_identities","One phone associated with several identities"),("device","one_device_many_sims","One device used by many SIMs"),("vehicle","shared_identifier","Vehicle shared across identities"),("account","shared_identifier","Account shared across identities")):
            rows=connection.execute("""SELECT target.id,COUNT(DISTINCT source.id) count,GROUP_CONCAT(DISTINCT source.id) ids
                FROM relations r JOIN entities source ON source.id=r.subject_entity_id JOIN entities target ON target.id=r.object_entity_id
                WHERE target.type=? AND source.type IN ('person','imei','imsi') AND r.predicate IN ('uses','owns','registered_to','associated_with') AND r.negated=0 AND r.review_status!='rejected' GROUP BY target.id HAVING count>=?""",(target_type,self.shared_threshold)).fetchall()
            for row in rows:
                ids=[int(x) for x in row["ids"].split(",")]+[row["id"]];alerts.append(self._add(connection,alert_type,"high",min(.95,row["count"]/(self.shared_threshold*2)),title,"Multiple distinct entities share the same recorded identifier; review source evidence and resolution decisions.",{"count":row["count"],"threshold":self.shared_threshold,"identifier_type":target_type},ids))
        return alerts

    def _financial_rules(self,connection,events):
        alerts=[];g=nx.DiGraph();event_by_edge=defaultdict(list);amounts=defaultdict(list)
        for event,parts in events:
            sender=next((p["entity_id"] for p in parts if p["role"]=="sender"),None);receiver=next((p["entity_id"] for p in parts if p["role"]=="receiver"),None)
            if sender and receiver:g.add_edge(sender,receiver);event_by_edge[(sender,receiver)].append(event["id"])
            if event.get("amount") is not None:amounts[round(float(event["amount"]),2)].append(event)
        for cycle in nx.simple_cycles(g,length_bound=6):
            if len(cycle)>=2:
                event_ids=[]
                for i,node in enumerate(cycle):event_ids+=event_by_edge[(node,cycle[(i+1)%len(cycle)])]
                alerts.append(self._add(connection,"circular_financial_transfers","high",.9,"Circular transfer path","Recorded transfers form a directed cycle. This is unusual activity requiring source review, not proof of wrongdoing.",{"cycle":cycle,"length":len(cycle)},cycle,event_ids))
        for node in g:
            incoming=list(g.predecessors(node));outgoing=list(g.successors(node))
            if len(incoming)>=2 and len(outgoing)>=2:alerts.append(self._add(connection,"transaction_fan_in_fan_out","high",.82,"Transaction fan-in followed by fan-out","An account receives from and sends to several distinct accounts.",{"incoming":len(incoming),"outgoing":len(outgoing),"threshold":2},[*incoming,node,*outgoing]))
        for amount,items in amounts.items():
            if len(items)>=3:alerts.append(self._add(connection,"repeated_amount_near_threshold","medium",.7,"Repeated transaction amount","The same transaction amount repeats at least three times.",{"amount":amount,"repeat_count":len(items),"threshold":3},event_ids=[e["id"] for e in items]))
        for threshold in self.amount_thresholds:
            near=[event for amount,items in amounts.items() if abs(amount-threshold)<=max(1,threshold*.02) for event in items]
            if len(near)>=2:alerts.append(self._add(connection,"repeated_amount_near_threshold","medium",.74,"Repeated amounts near configured threshold","Multiple transactions fall within two percent of a configured review threshold.",{"amount_threshold":threshold,"tolerance_percent":2,"count":len(near),"minimum_count":2},event_ids=[e["id"] for e in near]))
        return alerts

    def _travel_rules(self,connection):
        alerts=[];rows=connection.execute("""SELECT p.entity_id,e.id,e.event_time,e.location_entity_id FROM events e JOIN event_participants p ON p.event_id=e.id
            WHERE e.location_entity_id IS NOT NULL AND e.event_time IS NOT NULL AND e.review_status!='rejected' ORDER BY p.entity_id,e.event_time""").fetchall();grouped=defaultdict(list)
        for row in rows:grouped[row["entity_id"]].append(row)
        for entity,items in grouped.items():
            for left,right in zip(items,items[1:]):
                a,b=_dt(left["event_time"]),_dt(right["event_time"])
                if a and b and left["location_entity_id"]!=right["location_entity_id"] and b-a<=timedelta(minutes=30):alerts.append(self._add(connection,"unlikely_travel","medium",.72,"Rapid location change","Two evidence events place the same entity at different locations within 30 minutes. Distance is unknown, so investigator review is required.",{"minutes":(b-a).total_seconds()/60,"threshold_minutes":30,"location_ids":[left["location_entity_id"],right["location_entity_id"]]},[entity,left["location_entity_id"],right["location_entity_id"]],[left["id"],right["id"]]))
        return alerts

    def _bridge_rules(self,connection):
        g=nx.Graph();g.add_edges_from((r[0],r[1]) for r in connection.execute("SELECT subject_entity_id,object_entity_id FROM relations WHERE negated=0 AND review_status!='rejected'"))
        if len(g)<4:return []
        bridges=nx.betweenness_centrality(g);return [self._add(connection,"new_cross_community_bridge","medium",score,"Structural bridge","This entity has high betweenness and may connect otherwise separate network regions.",{"betweenness":score,"threshold":.25},[node]) for node,score in bridges.items() if score>=.25]

    def _event_proximity_rules(self,connection,calls):
        alerts=[];other=self._events(connection,"incident")+self._events(connection,"meeting")+self._events(connection,"arrest")
        for call,parts in calls:
            ct=_dt(call["event_time"])
            if not ct:continue
            call_ids={p["entity_id"] for p in parts}
            for event,event_parts in other:
                et=_dt(event["event_time"]);shared=call_ids&{p["entity_id"] for p in event_parts}
                if et and shared and abs(et-ct)<=timedelta(hours=1):alerts.append(self._add(connection,"communication_near_event","medium",.68,"Communication near recorded event","A call involving the same entity occurs within one hour of another recorded event.",{"minutes_apart":abs((et-ct).total_seconds())/60,"threshold_minutes":60},shared,[call["id"],event["id"]]))
        return alerts

    def _rapid_identity_rules(self,connection):
        rows=connection.execute("SELECT subject_entity_id,object_entity_id,event_time FROM relations r JOIN entities e ON e.id=r.object_entity_id WHERE r.predicate='uses' AND e.type IN ('imei','imsi','device') AND r.event_time IS NOT NULL AND r.negated=0 ORDER BY subject_entity_id,event_time").fetchall();grouped=defaultdict(list)
        for r in rows:grouped[r["subject_entity_id"]].append(r)
        alerts=[]
        for entity,items in grouped.items():
            for i,item in enumerate(items):
                start=_dt(item["event_time"]);window={r["object_entity_id"] for r in items[i:] if start and _dt(r["event_time"]) and _dt(r["event_time"])-start<=timedelta(hours=24)}
                if len(window)>=3:alerts.append(self._add(connection,"rapid_sim_device_identity_change","high",.84,"Rapid SIM/device identity changes","At least three device or subscriber identifiers are linked within 24 hours.",{"count":len(window),"window_hours":24,"threshold":3},[entity,*window]));break
        return alerts


def run_isolation_forest(connection:sqlite3.Connection,enabled:bool,min_samples:int,contamination:float)->dict:
    count=connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    if not enabled:return {"status":"disabled","reason":"TRACEPOINT_ISOLATION_FOREST_ENABLED is false"}
    if count<min_samples:return {"status":"disabled","reason":f"insufficient data: {count} events; minimum is {min_samples}"}
    try:from sklearn.ensemble import IsolationForest
    except ImportError:return {"status":"disabled","reason":"scikit-learn optional dependency is not installed"}
    rows=connection.execute("SELECT id,COALESCE(amount,0) amount,confidence FROM events ORDER BY id").fetchall();features=[[float(r["amount"]),float(r["confidence"])] for r in rows];model=IsolationForest(contamination=contamination,random_state=42).fit(features);predictions=model.predict(features);scores=model.decision_function(features);unusual=[]
    connection.execute("INSERT INTO model_runs(run_type,model_name,model_version,metadata_json) VALUES ('unusual_activity','IsolationForest','sklearn-local',?)",(json.dumps({"samples":count,"contamination":contamination,"features":["amount","confidence"]}),))
    for row,prediction,score in zip(rows,predictions,scores):
        if prediction!=-1:continue
        values={"event_id":row["id"],"amount":row["amount"],"confidence":row["confidence"],"anomaly_score":float(-score),"features":["amount","confidence"],"contamination":contamination}
        existing=connection.execute("SELECT a.id FROM alerts a JOIN alert_events ae ON ae.alert_id=a.id WHERE a.alert_type='statistical_unusual_activity' AND ae.event_id=?",(row["id"],)).fetchone()
        if not existing:
            alert_id=connection.execute("INSERT INTO alerts(alert_type,severity,score,title,explanation,supporting_features_json,review_status,confidence,model_name,model_version) VALUES ('statistical_unusual_activity','medium',?,'Unusual event feature profile','Isolation Forest marked this numeric event profile as unusual. This is not evidence of guilt or criminality.',?,'unreviewed',?,'IsolationForest','sklearn-local')",(min(1,max(0,float(-score))),json.dumps(values,sort_keys=True),min(.8,max(.5,float(-score))))).lastrowid
            connection.execute("INSERT OR IGNORE INTO alert_events VALUES (?,?)",(alert_id,row["id"]))
        unusual.append(values)
    return {"status":"complete","samples":count,"unusual_count":len(unusual),"label":"unusual activity","contributing_features":unusual}

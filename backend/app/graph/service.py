from __future__ import annotations

import json
import sqlite3
from collections import deque

import networkx as nx

from ..domain import GraphFilters


def _relation_rows(connection:sqlite3.Connection,filters:GraphFilters):
    clauses=["r.confidence>=?"];params:list=[filters.min_confidence]
    if filters.document_id is not None:clauses.append("EXISTS(SELECT 1 FROM relation_evidence x WHERE x.relation_id=r.id AND x.document_id=?)");params.append(filters.document_id)
    if filters.predicates:clauses.append(f"r.predicate IN ({','.join('?' for _ in filters.predicates)})");params.extend(filters.predicates)
    if filters.review_status:clauses.append(f"r.review_status IN ({','.join('?' for _ in filters.review_status)})");params.extend(filters.review_status)
    if not filters.include_mentions and "mentioned_with" not in filters.predicates:clauses.append("r.predicate!='mentioned_with'")
    if not filters.include_rejected:clauses.append("r.review_status!='rejected' AND r.information_status!='rejected' AND r.negated=0")
    if filters.date_from:clauses.append("COALESCE(r.event_time,r.created_at)>=?");params.append(filters.date_from)
    if filters.date_to:clauses.append("COALESCE(r.event_time,r.created_at)<=?");params.append(filters.date_to)
    sql="SELECT r.* FROM relations r WHERE "+" AND ".join(clauses)+" ORDER BY r.confidence DESC,r.id LIMIT ?";params.append(filters.limit)
    return connection.execute(sql,params).fetchall()


def build_multidigraph(connection:sqlite3.Connection,filters:GraphFilters|None=None)->nx.MultiDiGraph:
    filters=filters or GraphFilters();graph=nx.MultiDiGraph()
    for row in connection.execute("SELECT * FROM entities"):graph.add_node(row["id"],kind="entity",**dict(row))
    for row in _relation_rows(connection,filters):graph.add_edge(row["subject_entity_id"],row["object_entity_id"],key=f"relation-{row['id']}",kind="relation",**dict(row))
    if filters.include_events:
        event_sql="SELECT * FROM events WHERE review_status!='rejected'";params=[]
        if filters.document_id is not None:event_sql+=" AND source_document_id=?";params.append(filters.document_id)
        if filters.date_from:event_sql+=" AND COALESCE(event_time,created_at)>=?";params.append(filters.date_from)
        if filters.date_to:event_sql+=" AND COALESCE(event_time,created_at)<=?";params.append(filters.date_to)
        for event in connection.execute(event_sql,params):
            node=f"event-{event['id']}";graph.add_node(node,kind="event",**dict(event))
            for p in connection.execute("SELECT * FROM event_participants WHERE event_id=?",(event["id"],)):graph.add_edge(p["entity_id"],node,key=f"participant-{event['id']}-{p['entity_id']}-{p['role']}",kind="event_participation",event_id=event["id"],predicate="participant_in",confidence=p["confidence"],review_status=event["review_status"],role=p["role"],event_time=event["event_time"],extraction_method=event["extraction_method"])
            if event["location_entity_id"]:graph.add_edge(node,event["location_entity_id"],key=f"event-location-{event['id']}",kind="event_participation",event_id=event["id"],predicate="located_at",confidence=event["confidence"],review_status=event["review_status"],role="location",event_time=event["event_time"],extraction_method=event["extraction_method"])
    return graph


def build_graph(connection:sqlite3.Connection,filters:GraphFilters)->dict:
    graph=build_multidigraph(connection,filters);allowed=set(graph.nodes)
    if filters.entity_id is None:
        connected={node for edge in graph.edges for node in edge}
        if filters.include_predictions:
            for row in connection.execute("SELECT subject_entity_id,object_entity_id FROM predicted_relations WHERE confidence>=? AND review_status!='rejected' ORDER BY confidence DESC LIMIT ?",(filters.min_confidence,filters.limit)):
                connected.update((row[0],row[1]))
        allowed=connected or set(sorted((n for n in graph.nodes if isinstance(n,int)),key=str)[:filters.limit])
        if len(allowed)>filters.limit*2:allowed=set(sorted(allowed,key=str)[:filters.limit*2])
    if filters.entity_id is not None:
        if filters.entity_id not in graph:return {"nodes":[],"edges":[],"truncated":False,"filters":filters.model_dump()}
        allowed={filters.entity_id};queue=deque([(filters.entity_id,0)])
        while queue:
            current,depth=queue.popleft()
            if depth>=filters.depth:continue
            neighbors=set(graph.successors(current))|set(graph.predecessors(current))
            for neighbor in sorted(neighbors,key=str):
                if neighbor not in allowed:allowed.add(neighbor);queue.append((neighbor,depth+1))
    if filters.entity_types:
        typed={n for n,d in graph.nodes(data=True) if d.get("kind")=="event" or d.get("type") in filters.entity_types};allowed&=typed
    sub=graph.subgraph(allowed).copy();entity_graph=nx.MultiDiGraph((u,v,k,d) for u,v,k,d in sub.edges(keys=True,data=True) if isinstance(u,int) and isinstance(v,int))
    simple=nx.DiGraph();simple.add_nodes_from(n for n in sub if isinstance(n,int))
    for u,v,d in entity_graph.edges(data=True):simple.add_edge(u,v,weight=simple.get_edge_data(u,v,{}).get("weight",0)+float(d.get("confidence",0)))
    degree=dict(simple.degree());between=nx.betweenness_centrality(simple.to_undirected(),weight=None) if simple else {}
    nodes=[]
    for node,data in sub.nodes(data=True):
        if data.get("kind")=="event":nodes.append({"id":str(node),"node_kind":"event","type":"event","value":data.get("description") or data.get("event_type"),"event_type":data.get("event_type"),"event_time":data.get("event_time"),"confidence":data.get("confidence"),"review_status":data.get("review_status")})
        else:nodes.append({"id":node,"node_kind":"entity","type":data["type"],"value":data["canonical_value"],"first_seen_doc_id":data["first_seen_doc_id"],"review_status":data["review_status"],"resolution_confidence":data["resolution_confidence"],"degree_centrality":degree.get(node,0),"betweenness_centrality":round(between.get(node,0),6)})
    edges=[]
    for u,v,key,data in sub.edges(keys=True,data=True):
        if data.get("kind")=="relation":
            evidence=connection.execute("SELECT document_id,chunk_id,evidence_text,start_offset,end_offset,evidence_confidence FROM relation_evidence WHERE relation_id=? ORDER BY evidence_confidence DESC,id",(data["id"],)).fetchall()
            edges.append({"id":f"relation-{data['id']}","relation_id":data["id"],"source":str(u),"target":str(v),"subject_entity_id":u,"object_entity_id":v,"predicate":data["predicate"],"confidence":data["confidence"],"confidence_components":json.loads(data["confidence_components_json"]),"extraction_method":data["extraction_method"],"review_status":data["review_status"],"information_status":data["information_status"],"negated":bool(data["negated"]),"hypothetical":bool(data["hypothetical"]),"alleged":bool(data["alleged"]),"event_time":data["event_time"],"evidence":[dict(r) for r in evidence]})
        else:
            evidence=[dict(r) for r in connection.execute("SELECT document_id,chunk_id,evidence_text,start_offset,end_offset,confidence evidence_confidence FROM event_evidence WHERE event_id=? ORDER BY confidence DESC,id",(data.get("event_id"),))]
            source_data=sub.nodes[u];target_data=sub.nodes[v]
            edges.append({"id":str(key),"source":str(u),"target":str(v),"subject_value":source_data.get("canonical_value") or source_data.get("description") or str(u),"object_value":target_data.get("canonical_value") or target_data.get("description") or str(v),"predicate":data.get("predicate"),"confidence":data.get("confidence"),"confidence_components":{"event_or_participant_confidence":data.get("confidence"),"formula":"event evidence confidence"},"extraction_method":data.get("extraction_method"),"review_status":data.get("review_status"),"information_status":"observed","role":data.get("role"),"event_time":data.get("event_time"),"negated":False,"hypothetical":False,"alleged":False,"evidence":evidence})
    if filters.include_predictions:
        for row in connection.execute("SELECT * FROM predicted_relations WHERE confidence>=? AND review_status!='rejected' ORDER BY confidence DESC LIMIT ?",(filters.min_confidence,filters.limit)):
            if row["subject_entity_id"] in allowed and row["object_entity_id"] in allowed:edges.append({"id":f"prediction-{row['id']}","source":str(row["subject_entity_id"]),"target":str(row["object_entity_id"]),"predicate":row["predicate"],"confidence":row["confidence"],"review_status":row["review_status"],"information_status":"predicted","model_name":row["model_name"],"model_version":row["model_version"],"evidence":[]})
    return {"nodes":nodes,"edges":edges,"truncated":len(edges)>=filters.limit,"filters":filters.model_dump()}

from __future__ import annotations

import sqlite3
from collections import Counter

import networkx as nx

from ..domain import GraphFilters
from ..graph.service import build_multidigraph

DEFAULT_WEIGHTS={"pagerank":.25,"betweenness":.2,"weighted_degree":.15,"closeness":.1,"coreness":.1,"relation_diversity":.08,"source_diversity":.07,"bridge_score":.03,"temporal_activity":.02}


def _entity_graph(connection:sqlite3.Connection,date_from:str|None=None,date_to:str|None=None,predicate:str|None=None,review_status:list[str]|None=None):
    multi=build_multidigraph(connection,GraphFilters(date_from=date_from,date_to=date_to,predicates=[predicate] if predicate else [],include_events=False,review_status=review_status or ["confirmed","unreviewed"]));g=nx.DiGraph()
    for node,data in multi.nodes(data=True):
        if isinstance(node,int):g.add_node(node,**data)
    for u,v,data in multi.edges(data=True):
        if isinstance(u,int) and isinstance(v,int):g.add_edge(u,v,weight=g.get_edge_data(u,v,{}).get("weight",0)+float(data.get("confidence",0)))
    return g,multi


def communities(connection:sqlite3.Connection,date_from:str|None=None,date_to:str|None=None,predicate:str|None=None,review_status:list[str]|None=None)->list[dict]:
    g,_=_entity_graph(connection,date_from,date_to,predicate,review_status);undirected=g.to_undirected()
    if not undirected:return []
    groups=nx.community.louvain_communities(undirected,weight="weight",seed=42) if undirected.number_of_edges() else [{n} for n in undirected]
    return [{"community_id":i+1,"size":len(group),"entity_ids":sorted(group),"label":f"Community {i+1}"} for i,group in enumerate(sorted(groups,key=lambda x:(-len(x),min(x))))]


def influence_metrics(connection:sqlite3.Connection,date_from:str|None=None,date_to:str|None=None,weights:dict[str,float]|None=None,predicate:str|None=None,review_status:list[str]|None=None)->dict:
    weights=weights or DEFAULT_WEIGHTS;g,multi=_entity_graph(connection,date_from,date_to,predicate,review_status)
    if not g:return {"items":[],"weights":weights,"formula":"weighted sum of normalized components","date_from":date_from,"date_to":date_to}
    undirected=g.to_undirected();n=max(1,len(g)-1);pagerank=nx.pagerank(g,weight="weight");between=nx.betweenness_centrality(undirected,weight=None);close=nx.closeness_centrality(undirected);core=nx.core_number(nx.Graph(undirected)) if undirected.number_of_edges() else {node:0 for node in g};max_core=max(core.values(),default=1) or 1
    groups=communities(connection,date_from,date_to,predicate,review_status);community_by={node:item["community_id"] for item in groups for node in item["entity_ids"]};items=[]
    for node,data in g.nodes(data=True):
        incident=list(multi.in_edges(node,data=True))+list(multi.out_edges(node,data=True));predicates={x[2].get("predicate") for x in incident};docs=set();times=[]
        for edge in incident:
            relation_id=edge[2].get("id")
            if relation_id:
                docs.update(r[0] for r in connection.execute("SELECT DISTINCT document_id FROM relation_evidence WHERE relation_id=?",(relation_id,)));times.extend([edge[2].get("event_time") or edge[2].get("created_at")])
        neighbor_communities={community_by.get(x) for x in set(g.predecessors(node))|set(g.successors(node))}-{None};bridge=min(1,len(neighbor_communities)/3);components={"in_degree":g.in_degree(node)/n,"out_degree":g.out_degree(node)/n,"weighted_degree":sum(float(x[2].get("weight",1)) for x in g.in_edges(node,data=True))+sum(float(x[2].get("weight",1)) for x in g.out_edges(node,data=True)),"pagerank":pagerank.get(node,0),"betweenness":between.get(node,0),"closeness":close.get(node,0),"coreness":core.get(node,0)/max_core,"relation_diversity":len(predicates)/max(1,len(incident)),"source_diversity":min(1,len(docs)/5),"bridge_score":bridge,"temporal_activity":min(1,len([t for t in times if t])/10)}
        normalized={**components,"weighted_degree":min(1,components["weighted_degree"]/max(1,2*n))};combined=sum(normalized.get(key,0)*value for key,value in weights.items())
        items.append({"entity_id":node,"value":data["canonical_value"],"type":data["type"],"combined_score":round(combined,6),"components":{k:round(v,6) for k,v in components.items()},"community_id":community_by.get(node)})
    return {"items":sorted(items,key=lambda x:x["combined_score"],reverse=True),"weights":weights,"formula":"Σ normalized_component × configured_weight","date_from":date_from,"date_to":date_to,"predicate":predicate,"review_status":review_status or ["confirmed","unreviewed"]}


def timeline(connection:sqlite3.Connection,entity_id:int|None=None)->list[dict]:
    clause="WHERE p.entity_id=?" if entity_id else "";params=(entity_id,) if entity_id else ()
    events=connection.execute(f"SELECT e.*,GROUP_CONCAT(p.entity_id) entity_ids FROM events e LEFT JOIN event_participants p ON p.event_id=e.id {clause} GROUP BY e.id ORDER BY COALESCE(e.event_time,e.created_at)",params).fetchall()
    return [{**dict(e),"entity_ids":[int(x) for x in (e["entity_ids"] or "").split(",") if x]} for e in events]

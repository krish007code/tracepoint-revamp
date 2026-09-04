import dagre from "@dagrejs/dagre";
import {MarkerType,type Edge,type Node} from "@xyflow/react";
import type {Community,GraphData,GraphEdge,GraphNode} from "./types";
import {edgeLabel,type PathStep} from "./presentation";

export const NODE_WIDTH=188;
export const NODE_HEIGHT=68;

const palette:Record<string,string>={called:"#79a8ff",messaged:"#9f91e8",contacted:"#78a7b6",uses:"#d7a94a",owns:"#da8b4f",registered_to:"#d5817c",transferred_money_to:"#63b993",received_money_from:"#63b993",seen_at:"#9d83cc",located_at:"#8f7bc6",member_of:"#66ad7c",employed_by:"#60aaa3",associated_with:"#8a989f",mentioned_with:"#728089",participant_in:"#c99b41"};
export function edgeVisual(edge:GraphEdge){const predicted=edge.information_status==="predicted",rejected=edge.review_status==="rejected",co=edge.predicate==="mentioned_with",qualified=edge.negated||edge.hypothetical||edge.alleged;return{stroke:rejected||edge.negated?"#c96c6c":palette[edge.predicate]??"#78909c",strokeDasharray:predicted?"8 6":co?"2 6":qualified?"5 4":undefined,opacity:Math.max(.52,Math.min(1,edge.confidence)),strokeWidth:edge.review_status==="confirmed"?2.6:1.8};}

export function aggregateEdges(edges:GraphEdge[]){const groups=new Map<string,GraphEdge[]>();for(const edge of edges){const key=[edge.source,edge.target,edge.predicate,edge.role??"",edge.information_status,edge.review_status,Boolean(edge.negated),Boolean(edge.hypothetical),Boolean(edge.alleged)].join("|");groups.set(key,[...(groups.get(key)??[]),edge]);}return [...groups.values()].map(records=>({primary:records[0],records}));}
export const selectionKind=(node:Pick<GraphNode,"node_kind">)=>node.node_kind;

export function stableTopologyLayout(graph:GraphData,compact=false):Map<string,{x:number;y:number}>{
 const nodeWidth=compact?160:NODE_WIDTH;const layout=new dagre.graphlib.Graph({directed:true,multigraph:true,compound:false});
 layout.setGraph({rankdir:"LR",ranksep:compact?96:124,nodesep:64,edgesep:38,marginx:compact?16:28,marginy:28,acyclicer:"greedy",ranker:"network-simplex"});layout.setDefaultEdgeLabel(()=>({}));
 for(const node of [...graph.nodes].sort((a,b)=>String(a.id).localeCompare(String(b.id))))layout.setNode(String(node.id),{width:nodeWidth,height:NODE_HEIGHT});
 graph.edges.forEach((edge,index)=>{if(layout.hasNode(edge.source)&&layout.hasNode(edge.target))layout.setEdge(edge.source,edge.target,{},`${edge.id}-${index}`)});dagre.layout(layout);
 const result=new Map<string,{x:number;y:number}>();for(const id of layout.nodes().sort()){const point=layout.node(id);result.set(id,{x:Math.round(point.x-nodeWidth/2),y:Math.round(point.y-NODE_HEIGHT/2)});}return result;
}

export function mapFlow(graph:GraphData,communities:Community[]=[],savedPositions:Map<string,{x:number;y:number}>=new Map(),selectedIds:Set<string>=new Set(),compact=false):{nodes:Node[];edges:Edge[]}{
 const positions=stableTopologyLayout(graph,compact);const aggregates=aggregateEdges(graph.edges);const neighborhood=new Set(selectedIds);for(const edge of graph.edges){if(selectedIds.has(edge.source)||selectedIds.has(edge.target)){neighborhood.add(edge.source);neighborhood.add(edge.target)}}const dim=selectedIds.size>0;
 const nodes=graph.nodes.map(item=>{const id=String(item.id);return{id,type:item.node_kind,position:savedPositions.get(id)??positions.get(id)??{x:0,y:0},className:dim&&!neighborhood.has(id)?"is-dimmed":"",data:{label:item.value,entityType:item.type,eventType:item.event_type,reviewStatus:item.review_status,communityId:communities.find(c=>c.entity_ids.includes(Number(item.id)))?.community_id,compact}}});
 const edges=aggregates.map(({primary,records})=>{const visual=edgeVisual(primary);const active=!dim||selectedIds.has(primary.source)||selectedIds.has(primary.target);const count=records.length;const base=edgeLabel(primary);const label=count>1?(primary.predicate==="called"||primary.predicate==="contacted"?`${count} recorded calls`:`${count} × ${base}`):base;return{id:`aggregate:${records.map(x=>x.id).join(",")}`,source:primary.source,target:primary.target,label,type:"smoothstep",markerEnd:{type:MarkerType.ArrowClosed,color:visual.stroke,width:18,height:18},animated:false,style:{...visual,opacity:active?visual.opacity:.12},labelStyle:{fill:active?"#d2d9db":"#66737a",fontSize:12,fontWeight:650},labelBgStyle:{fill:"#11191e",fillOpacity:.96},labelBgPadding:[7,5] as [number,number],data:{record:primary,records}}});return{nodes,edges};
}

export function shortestPath(edges:GraphEdge[],from:string,to:string):PathStep[]{const adjacency=new Map<string,Array<{next:string;edge:GraphEdge;reversed:boolean}>>();for(const edge of edges){adjacency.set(edge.source,[...(adjacency.get(edge.source)??[]),{next:edge.target,edge,reversed:false}]);adjacency.set(edge.target,[...(adjacency.get(edge.target)??[]),{next:edge.source,edge,reversed:true}]);}const queue=[from],seen=new Set([from]),previous=new Map<string,{node:string;edge:GraphEdge;reversed:boolean}>();while(queue.length){const current=queue.shift()!;if(current===to)break;for(const item of adjacency.get(current)??[]){if(!seen.has(item.next)){seen.add(item.next);previous.set(item.next,{node:current,edge:item.edge,reversed:item.reversed});queue.push(item.next)}}}if(!seen.has(to))return[];const path:PathStep[]=[];let cursor=to;while(cursor!==from){const step=previous.get(cursor);if(!step)return[];path.unshift({edge:step.edge,from:step.node,to:cursor,reversed:step.reversed});cursor=step.node;}return path;}

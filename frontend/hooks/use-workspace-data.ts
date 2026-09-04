"use client";

import {useCallback,useEffect,useRef,useState} from "react";
import {api} from "@/lib/api";
import type {AlertRecord,Community,DocumentRecord,GraphData,GraphFilters,HistoryRecord,InfluenceResponse,MergeCandidate,TimelineEvent} from "@/lib/types";

const emptyGraph:GraphData={nodes:[],edges:[],truncated:false,filters:{}};
export type SectionErrors=Partial<Record<"sources"|"graph"|"review"|"timeline"|"metrics"|"queries",string>>;
const message=(reason:unknown)=>reason instanceof Error?reason.message:"The local service did not respond.";

export function useWorkspaceData(filters:GraphFilters){
 const[files,setFiles]=useState<DocumentRecord[]>([]),[graph,setGraph]=useState<GraphData>(emptyGraph),[allGraph,setAllGraph]=useState<GraphData>(emptyGraph),[history,setHistory]=useState<HistoryRecord[]>([]),[alerts,setAlerts]=useState<AlertRecord[]>([]),[merges,setMerges]=useState<MergeCandidate[]>([]),[timeline,setTimeline]=useState<TimelineEvent[]>([]),[influence,setInfluence]=useState<InfluenceResponse>({items:[],weights:{},formula:""}),[communities,setCommunities]=useState<Community[]>([]),[loading,setLoading]=useState(true),[errors,setErrors]=useState<SectionErrors>({});
 const mounted=useRef(true);useEffect(()=>{mounted.current=true;return()=>{mounted.current=false}},[]);
 const refresh=useCallback(async()=>{const base:GraphFilters={entityTypes:[],predicates:[],minConfidence:0,reviewStatus:[],dateFrom:"",dateTo:"",documentId:"",depth:1,includeEvents:false,includePredictions:false,includeRejected:false};const entries=await Promise.allSettled([api.files(),api.graph(filters),api.graph(base),api.history(),api.alerts(),api.merges(),api.timeline(),api.influence(),api.communities()]);if(!mounted.current)return;const next:SectionErrors={};const apply=<T,>(index:number,key:keyof SectionErrors,set:(value:T)=>void)=>{const item=entries[index];if(item.status==="fulfilled")set(item.value as T);else next[key]=message(item.reason)};apply<DocumentRecord[]>(0,"sources",setFiles);apply<GraphData>(1,"graph",setGraph);apply<GraphData>(2,"graph",setAllGraph);apply<HistoryRecord[]>(3,"queries",setHistory);apply<AlertRecord[]>(4,"review",setAlerts);apply<MergeCandidate[]>(5,"review",setMerges);apply<TimelineEvent[]>(6,"timeline",setTimeline);apply<InfluenceResponse>(7,"metrics",setInfluence);apply<Community[]>(8,"metrics",setCommunities);setErrors(next);setLoading(false)},[filters]);
 useEffect(()=>{const task=window.setTimeout(()=>void refresh(),0);return()=>window.clearTimeout(task)},[refresh]);useEffect(()=>{const poll=window.setInterval(()=>void refresh(),10000);return()=>window.clearInterval(poll)},[refresh]);
 return{files,graph,allGraph,history,alerts,merges,timeline,influence,communities,loading,errors,refresh};
}

"use client";

import {useCallback,useEffect,useRef,useState} from "react";
import {api} from "@/lib/api";
import {requestsForView,type WorkspaceView} from "@/lib/workspace-load-plan";
import type {AlertRecord,Community,DocumentRecord,GraphData,GraphFilters,HistoryRecord,InfluenceResponse,MergeCandidate,TimelineEvent} from "@/lib/types";

const emptyGraph:GraphData={nodes:[],edges:[],truncated:false,filters:{}};
const emptyInfluence:InfluenceResponse={items:[],weights:{},formula:""};
const baseFilters:GraphFilters={entityTypes:[],predicates:[],minConfidence:0,reviewStatus:[],dateFrom:"",dateTo:"",documentId:"",depth:1,includeEvents:false,includePredictions:true,includeRejected:true};
const eventFilters:GraphFilters={...baseFilters,includeEvents:true};
export type DataSection="files"|"graph"|"timeline"|"influence"|"alerts"|"history";
export type LoadingStates=Record<DataSection,boolean>;
export type SectionErrors=Partial<Record<DataSection,string>>;
export type StaleStates=Record<"graph"|"timeline"|"influence"|"alerts",boolean>;

const message=(reason:unknown)=>reason instanceof Error?reason.message:"The local service did not respond.";
const isAbort=(reason:unknown)=>reason instanceof DOMException&&reason.name==="AbortError";

export function useWorkspaceData(filters:GraphFilters,activeView:WorkspaceView){
 const[files,setFiles]=useState<DocumentRecord[]>([]),[totalFiles,setTotalFiles]=useState(0),[workspaceVersion,setWorkspaceVersion]=useState(0);
 const[graph,setGraph]=useState<GraphData>(emptyGraph),[allGraph,setAllGraph]=useState<GraphData>(emptyGraph),[eventGraph,setEventGraph]=useState<GraphData>(emptyGraph);
 const[history,setHistory]=useState<HistoryRecord[]>([]),[alerts,setAlerts]=useState<AlertRecord[]>([]),[merges,setMerges]=useState<MergeCandidate[]>([]),[timeline,setTimeline]=useState<TimelineEvent[]>([]),[influence,setInfluence]=useState<InfluenceResponse>(emptyInfluence),[communities,setCommunities]=useState<Community[]>([]);
 const[loading,setLoading]=useState<LoadingStates>({files:false,graph:false,timeline:false,influence:false,alerts:false,history:false});
 const[errors,setErrors]=useState<SectionErrors>({});
 const[stale,setStale]=useState<StaleStates>({graph:true,timeline:true,influence:true,alerts:true});
 const controllers=useRef<Partial<Record<DataSection,AbortController>>>({});
 const requestIds=useRef<Record<DataSection,number>>({files:0,graph:0,timeline:0,influence:0,alerts:0,history:0});
 const sourceRefreshTimer=useRef<ReturnType<typeof setTimeout>|null>(null);
 const loadedViews=useRef(new Set<string>());
 const lastActiveView=useRef<WorkspaceView|null>(null);

 const run=useCallback(async function run<T>(section:DataSection,request:(signal:AbortSignal)=>Promise<T>,apply:(value:T)=>void){
  controllers.current[section]?.abort();
  const controller=new AbortController(),requestId=++requestIds.current[section];controllers.current[section]=controller;
  setLoading(current=>({...current,[section]:true}));
  setErrors(current=>{const next={...current};delete next[section];return next});
  try{const value=await request(controller.signal);if(requestIds.current[section]===requestId&&!controller.signal.aborted)apply(value)}
  catch(reason){if(!isAbort(reason)&&requestIds.current[section]===requestId)setErrors(current=>({...current,[section]:message(reason)}))}
  finally{if(requestIds.current[section]===requestId)setLoading(current=>({...current,[section]:false}))}
 },[]);

 const refreshFiles=useCallback(async(offset=0)=>run("files",signal=>api.files(100,offset,signal),page=>{
  setFiles(current=>offset===0?page.items:[...current,...page.items.filter(item=>!current.some(existing=>existing.id===item.id))]);
  setTotalFiles(page.total);setWorkspaceVersion(page.workspace_version);
 }),[run]);

 const scheduleFilesRefresh=useCallback(async()=>{
  if(sourceRefreshTimer.current)clearTimeout(sourceRefreshTimer.current);
  sourceRefreshTimer.current=setTimeout(()=>{sourceRefreshTimer.current=null;void refreshFiles()},400);
 },[refreshFiles]);

 const addUploadedFile=useCallback((record:DocumentRecord)=>{
  setFiles(current=>[record,...current.filter(item=>item.id!==record.id)].slice(0,100));
  setTotalFiles(current=>current+1);if(record.workspace_version)setWorkspaceVersion(record.workspace_version);
 },[]);

 const markDerivedStale=useCallback(()=>setStale({graph:true,timeline:true,influence:true,alerts:true}),[]);

 const refreshGraph=useCallback(async()=>run("graph",signal=>api.graph(filters,signal),value=>{
  setGraph(value);setAllGraph(value);setWorkspaceVersion(value.workspace_version??workspaceVersion);setStale(current=>({...current,graph:false}));
 }),[filters,run,workspaceVersion]);

 const refreshReview=useCallback(async()=>run("alerts",async signal=>{
  const results=await Promise.allSettled([api.graph(baseFilters,signal),api.alerts(signal),api.merges(signal)]);
  const failed=results.find(result=>result.status==="rejected");if(failed?.status==="rejected")throw failed.reason;
  return{graph:(results[0] as PromiseFulfilledResult<GraphData>).value,alerts:(results[1] as PromiseFulfilledResult<AlertRecord[]>).value,merges:(results[2] as PromiseFulfilledResult<MergeCandidate[]>).value};
 },value=>{setAllGraph(value.graph);setAlerts(value.alerts);setMerges(value.merges);setStale(current=>({...current,alerts:false}))}),[run]);

 const refreshTimeline=useCallback(async()=>run("timeline",async signal=>{
  const results=await Promise.allSettled([api.timeline(undefined,signal),api.graph(eventFilters,signal)]);
  const failed=results.find(result=>result.status==="rejected");if(failed?.status==="rejected")throw failed.reason;
  return{timeline:(results[0] as PromiseFulfilledResult<TimelineEvent[]>).value,graph:(results[1] as PromiseFulfilledResult<GraphData>).value};
 },value=>{setTimeline(value.timeline);setEventGraph(value.graph);setStale(current=>({...current,timeline:false}))}),[run]);

 const refreshInfluence=useCallback(async()=>run("influence",async signal=>{
  const results=await Promise.allSettled([api.influence(signal),api.communities(signal)]);
  const failed=results.find(result=>result.status==="rejected");if(failed?.status==="rejected")throw failed.reason;
  return{influence:(results[0] as PromiseFulfilledResult<InfluenceResponse>).value,communities:(results[1] as PromiseFulfilledResult<Community[]>).value};
 },value=>{setInfluence(value.influence);setCommunities(value.communities);setStale(current=>({...current,influence:false}))}),[run]);

 const refreshHistory=useCallback(async()=>run("history",signal=>api.history(signal),setHistory),[run]);

 useEffect(()=>{const timer=setTimeout(()=>{void refreshFiles()},0);return()=>clearTimeout(timer)},[refreshFiles]);
 useEffect(()=>{
  const key=activeView==="map"?`map:${JSON.stringify(filters)}`:activeView;
  const opened=lastActiveView.current!==activeView;lastActiveView.current=activeView;
  const viewIsStale=(activeView==="map"&&stale.graph)||(activeView==="review"&&stale.alerts)||(activeView==="timeline"&&stale.timeline)||(activeView==="influence"&&stale.influence);
  if(loadedViews.current.has(key)&&!(opened&&viewIsStale))return;
  const timer=setTimeout(()=>{
   loadedViews.current.add(key);const request=requestsForView(activeView)[0];if(request==="graph")void refreshGraph();else if(request==="review")void refreshReview();else if(request==="timeline")void refreshTimeline();else if(request==="influence")void refreshInfluence();else if(request==="history")void refreshHistory();
  },0);return()=>clearTimeout(timer);
 },[activeView,filters,refreshGraph,refreshHistory,refreshInfluence,refreshReview,refreshTimeline,stale]);
 useEffect(()=>{if(!files.some(file=>file.processing_status==="pending"||file.processing_status==="processing"))return;const timer=setInterval(()=>void refreshFiles(),3000);return()=>clearInterval(timer)},[files,refreshFiles]);
 useEffect(()=>()=>{Object.values(controllers.current).forEach(controller=>controller?.abort());if(sourceRefreshTimer.current)clearTimeout(sourceRefreshTimer.current)},[]);

 return{files,totalFiles,workspaceVersion,graph,allGraph,eventGraph,history,alerts,merges,timeline,influence,communities,loading,errors,stale,refreshFiles,scheduleFilesRefresh,addUploadedFile,markDerivedStale,refreshGraph,refreshReview,refreshTimeline,refreshInfluence,refreshHistory,loadMoreFiles:()=>refreshFiles(files.length)};
}

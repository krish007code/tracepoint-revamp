"use client";

import {useRef,useState,type ChangeEvent,type DragEvent,type FormEvent} from "react";
import {AlertTriangle,Database,Download,FilePlus2,RefreshCw,Search,Trash2,Upload} from "lucide-react";
import {api} from "@/lib/api";
import {formatTime,entityLabel} from "@/lib/presentation";
import type {DocumentAnalysis,DocumentRecord,HistoryRecord} from "@/lib/types";

export function SourceLibrary({files,history,error,onRefresh,onInspect,onError}:{files:DocumentRecord[];history:HistoryRecord[];error?:string;onRefresh:()=>Promise<void>;onInspect:(report:DocumentAnalysis)=>void;onError:(message:string)=>void}){
 const picker=useRef<HTMLInputElement>(null);const[sourceType,setSourceType]=useState("other"),[busyId,setBusyId]=useState<number|string|null>(null),[dragging,setDragging]=useState(false),[query,setQuery]=useState("");
 async function upload(file?:File){if(!file)return;setBusyId("upload");try{await api.upload(file,sourceType);await onRefresh()}catch(e){onError(e instanceof Error?e.message:"Import failed.")}finally{setBusyId(null);if(picker.current)picker.current.value=""}}
 async function choose(event:ChangeEvent<HTMLInputElement>){await upload(event.target.files?.[0])}
 async function drop(event:DragEvent){event.preventDefault();setDragging(false);await upload(event.dataTransfer.files?.[0])}
 async function inspect(file:DocumentRecord){if(file.processing_status!=="done")return;setBusyId(file.id);try{onInspect(await api.documentAnalysis(file.id))}catch(e){onError(e instanceof Error?e.message:"Source analysis is unavailable.")}finally{setBusyId(null)}}
 async function retry(file:DocumentRecord){setBusyId(file.id);try{await api.retry(file.id);await onRefresh()}catch(e){onError(e instanceof Error?e.message:"Retry failed.");await onRefresh()}finally{setBusyId(null)}}
 async function download(file:DocumentRecord){try{const data=await api.structured(file.id),url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"})),a=document.createElement("a");a.href=url;a.download=`${file.filename}.canonical.json`;a.click();URL.revokeObjectURL(url)}catch(e){onError(e instanceof Error?e.message:"Canonical JSON is unavailable.")}}
 async function remove(file:DocumentRecord){if(!window.confirm(`Remove ${file.filename} and all evidence derived only from it?`))return;setBusyId(file.id);try{await api.remove(file.id);await onRefresh()}catch(e){onError(e instanceof Error?e.message:"Source removal failed.")}finally{setBusyId(null)}}
 async function ask(event:FormEvent){event.preventDefault();if(query.trim().length<2)return;setBusyId("query");try{await api.query(query.trim());setQuery("");await onRefresh()}catch(e){onError(e instanceof Error?e.message:"Query failed.")}finally{setBusyId(null)}}
 return <aside className="source-library" aria-label="Source library">
  <div className="source-heading"><div><span className="eyebrow">Source library</span><h2>Imported records</h2></div><span className="count-pill">{files.length}</span></div>
  <div className={`drop-zone ${dragging?"is-dragging":""}`} onDragEnter={e=>{e.preventDefault();setDragging(true)}} onDragOver={e=>e.preventDefault()} onDragLeave={()=>setDragging(false)} onDrop={drop}>
   <Upload size={18}/><div><strong>Import a local record</strong><span>TXT, MD, LOG, CSV, TSV, JSON, FIR or CDR</span></div>
   <select aria-label="Record type" value={sourceType} onChange={e=>setSourceType(e.target.value)}><option value="other">Narrative / other</option><option value="fir">FIR</option><option value="cdr">Call detail record</option><option value="financial">Financial record</option><option value="surveillance">Surveillance record</option><option value="social">Social record</option></select>
   <button className="primary-button" onClick={()=>picker.current?.click()} disabled={busyId!==null}><FilePlus2 size={16}/>{busyId==="upload"?"Importing…":"Choose file"}</button><input ref={picker} hidden type="file" accept=".txt,.md,.log,.csv,.tsv,.json,.fir,.cdr" onChange={choose}/>
  </div>
  {error&&<div className="section-error"><AlertTriangle size={16}/><span><strong>Sources unavailable</strong>{error}</span></div>}
  <div className="source-list">{files.length===0&&!error?<div className="empty-state compact"><Database size={22}/><strong>No sources imported</strong><p>Import a supported local file. Records stay on this device.</p></div>:files.map(file=><article className="source-row" key={file.id}>
   <button className="source-main" onClick={()=>void inspect(file)} disabled={file.processing_status!=="done"||busyId===file.id} aria-label={`Inspect ${file.filename}`}><span className={`status-dot ${file.processing_status}`} aria-hidden/><span><strong>{file.filename}</strong><small>{entityLabel(file.source_type)} · {formatTime(file.uploaded_at)}</small><em>{file.entity_count??0} grounded mentions · {file.relationship_count??0} direct relations · {file.event_count??0} events</em></span></button>
   <div className="source-actions">{file.processing_status==="failed"&&<p className="failure-message">{file.error_message||"Processing failed without a stored error message."}</p>}<span className={`status-badge ${file.processing_status}`}>{file.processing_status==="done"?"Processed":file.processing_status==="failed"?"Failed":file.processing_status==="pending"?"Queued":"Processing"}</span>{file.processing_status==="failed"&&<button onClick={()=>void retry(file)} disabled={busyId!==null}><RefreshCw size={14}/>{busyId===file.id?"Retrying…":"Retry"}</button>}<button className="icon-button" title="Download canonical JSON" aria-label={`Download canonical JSON for ${file.filename}`} onClick={()=>void download(file)} disabled={busyId!==null}><Download size={15}/></button><button className="icon-button danger" title="Remove source" aria-label={`Remove ${file.filename}`} onClick={()=>void remove(file)} disabled={busyId!==null||file.processing_status==="processing"}><Trash2 size={15}/></button></div>
  </article>)}</div>
  <form className="record-search" onSubmit={ask}><label htmlFor="record-query">Search records</label><div><Search size={16}/><input id="record-query" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Name, phone, account…"/><button disabled={busyId!==null||query.trim().length<2}>{busyId==="query"?"Searching…":"Search"}</button></div></form>
  {history.length>0&&<details className="query-log"><summary>Recent searches</summary>{history.slice(0,4).map(item=><div key={item.id}><strong>{item.query_text}</strong><span>{item.result_summary}</span></div>)}</details>}
 </aside>
}

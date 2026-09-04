"use client";

import {useRef,useState,type ChangeEvent,type DragEvent} from "react";
import {AlertTriangle,FilePlus2,Upload} from "lucide-react";
import {api} from "@/lib/api";
import {completeEvidenceUpload} from "@/lib/upload-flow";
import type {DocumentRecord} from "@/lib/types";

export function SourceLibrary({error,onRefresh,onUploaded,onGraphStale,onNotice,onError}:{error?:string;onRefresh:()=>Promise<void>;onUploaded:(record:DocumentRecord)=>void;onGraphStale:()=>void;onNotice:(message:string)=>void;onError:(message:string)=>void}){
 const picker=useRef<HTMLInputElement>(null);const[sourceType,setSourceType]=useState("other"),[importing,setImporting]=useState(false),[dragging,setDragging]=useState(false);
 async function upload(file?:File){if(!file)return;try{await completeEvidenceUpload({upload:()=>api.upload(file,sourceType),setImporting,onUploaded,refreshSources:onRefresh,markDerivedStale:onGraphStale,notify:onNotice,reportError:onError})}finally{if(picker.current)picker.current.value=""}}
 async function choose(event:ChangeEvent<HTMLInputElement>){await upload(event.target.files?.[0])}
 async function drop(event:DragEvent){event.preventDefault();setDragging(false);await upload(event.dataTransfer.files?.[0])}
 return <aside className="source-library" aria-label="Source library">
  <div className="source-heading"><div><span className="eyebrow">Source library</span><h2>Import records</h2></div></div>
  <div className={`drop-zone ${dragging?"is-dragging":""}`} onDragEnter={e=>{e.preventDefault();setDragging(true)}} onDragOver={e=>e.preventDefault()} onDragLeave={()=>setDragging(false)} onDrop={drop}>
   <Upload size={18}/><div><strong>Import a local record</strong><span>TXT, MD, LOG, CSV, TSV, JSON, FIR or CDR</span></div>
   <select aria-label="Record type" value={sourceType} onChange={e=>setSourceType(e.target.value)}><option value="other">Narrative / other</option><option value="fir">FIR</option><option value="cdr">Call detail record</option><option value="financial">Financial record</option><option value="surveillance">Surveillance record</option><option value="social">Social record</option></select>
   <button className="primary-button" onClick={()=>picker.current?.click()} disabled={importing}><FilePlus2 size={16}/>{importing?"Importing…":"Choose file"}</button><input ref={picker} hidden type="file" accept=".txt,.md,.log,.csv,.tsv,.json,.fir,.cdr" onChange={choose}/>
  </div>
  {error&&<div className="section-error"><AlertTriangle size={16}/><span><strong>Sources unavailable</strong>{error}</span></div>}
 </aside>
}

import type { DocumentAnalysis, DocumentRecord, EntityDetail, GraphData, HistoryRecord } from "./types";
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function request<T>(path:string, init?:RequestInit):Promise<T> {
  const response=await fetch(`${API_URL}${path}`,{...init,cache:"no-store"});
  const payload=await response.json().catch(()=>({}));
  if(!response.ok){const detail=payload.detail?.error??payload.detail??payload.error;throw new Error(typeof detail==="string"?detail:`Request failed (${response.status})`)}
  return payload as T;
}
export const api={
  files:()=>request<DocumentRecord[]>("/files"), graph:()=>request<GraphData>("/graph"), history:()=>request<HistoryRecord[]>("/history"),
  entity:(id:number)=>request<EntityDetail>(`/entities/${id}`),
  documentAnalysis:(id:number)=>request<DocumentAnalysis>(`/files/${id}/analysis`),
  structured:(id:number)=>request<Record<string,unknown>>(`/files/${id}/structured`),
  retry:(id:number)=>request<DocumentRecord>(`/files/${id}/retry`,{method:"POST"}),
  remove:(id:number)=>request<{id:number;deleted:boolean;stored_file_removed:boolean}>(`/files/${id}`,{method:"DELETE"}),
  query:(query_text:string)=>request<HistoryRecord>("/query",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({query_text})}),
  upload:(file:File,sourceType:string)=>{const data=new FormData();data.append("file",file);data.append("source_type",sourceType);return request<DocumentRecord>("/files",{method:"POST",body:data})},
};

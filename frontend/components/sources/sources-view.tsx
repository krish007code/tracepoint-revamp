"use client";

import {useRef,useState,type ChangeEvent,type DragEvent} from "react";
import {
 AlertTriangle,
 CheckCircle2,
 Clock3,
 Database,
 Download,
 FileCheck,
 FilePlus2,
 FileText,
 FileWarning,
 Filter,
 RefreshCw,
 Search,
 Trash2,
 Upload,
} from "lucide-react";
import {api} from "@/lib/api";
import {entityLabel,formatTime} from "@/lib/presentation";
import {completeEvidenceUpload} from "@/lib/upload-flow";
import type {
 DocumentAnalysis,
 DocumentRecord,
 HistoryRecord,
} from "@/lib/types";

type Props = {
 files: DocumentRecord[];
 totalFiles: number;
 loading: boolean;
 history: HistoryRecord[];
 error?: string;
 onRefresh: () => Promise<void>;
 onUploaded: (record: DocumentRecord) => void;
 onGraphStale: () => void;
 onNotice: (message: string) => void;
 onLoadMore: () => Promise<void>;
 onInspect: (report: DocumentAnalysis) => void;
 onError: (message: string) => void;
};

export function SourcesView({
 files,
 totalFiles,
 loading,
 history,
 error,
 onRefresh,
 onUploaded,
 onGraphStale,
 onNotice,
 onLoadMore,
 onInspect,
 onError,
}: Props) {
 const picker = useRef<HTMLInputElement>(null);
 const [sourceType, setSourceType] = useState("other");
 const [busyId, setBusyId] = useState<number | string | null>(null);
 const [importing, setImporting] = useState(false);
 const [dragging, setDragging] = useState(false);
 const [search, setSearch] = useState("");
 const [statusFilter, setStatusFilter] = useState<string>("all");

 async function upload(file?: File) {
  if (!file) return;
  try {
   await completeEvidenceUpload({
    upload:()=>api.upload(file,sourceType),setImporting,onUploaded,
    refreshSources:onRefresh,markDerivedStale:onGraphStale,notify:onNotice,reportError:onError,
   });
  } finally {
   if (picker.current) picker.current.value = "";
  }
 }

 async function choose(event: ChangeEvent<HTMLInputElement>) {
  await upload(event.target.files?.[0]);
 }

 async function drop(event: DragEvent) {
  event.preventDefault();
  setDragging(false);
  await upload(event.dataTransfer.files?.[0]);
 }

 async function inspect(file: DocumentRecord) {
  if (file.processing_status !== "done") return;
  setBusyId(file.id);
  try {
   onInspect(await api.documentAnalysis(file.id));
  } catch (e) {
   onError(e instanceof Error ? e.message : "Source analysis is unavailable.");
  } finally {
   setBusyId(null);
  }
 }

 async function retry(file: DocumentRecord) {
  setBusyId(file.id);
  try {
   await api.retry(file.id);
   onGraphStale();
   await onRefresh();
  } catch (e) {
   onError(e instanceof Error ? e.message : "Retry failed.");
   await onRefresh();
  } finally {
   setBusyId(null);
  }
 }

 async function download(file: DocumentRecord) {
  try {
   const data = await api.structured(file.id);
   const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], {type: "application/json"})
   );
   const a = document.createElement("a");
   a.href = url;
   a.download = `${file.filename}.canonical.json`;
   a.click();
   URL.revokeObjectURL(url);
  } catch (e) {
   onError(e instanceof Error ? e.message : "Canonical JSON is unavailable.");
  }
 }

 async function remove(file: DocumentRecord) {
  if (
   !window.confirm(
    `Remove ${file.filename} and all evidence derived only from it?`
   )
  )
   return;
  setBusyId(file.id);
  try {
   await api.remove(file.id);
   onGraphStale();
   await onRefresh();
  } catch (e) {
   onError(e instanceof Error ? e.message : "Source removal failed.");
  } finally {
   setBusyId(null);
  }
 }

 const filteredFiles = files.filter((file) => {
  if (statusFilter !== "all" && file.processing_status !== statusFilter) {
   return false;
  }
  if (search.trim()) {
   const q = search.trim().toLowerCase();
   return (
    file.filename.toLowerCase().includes(q) ||
    file.source_type.toLowerCase().includes(q)
   );
  }
  return true;
 });

 const counts = {
  total: totalFiles,
  done: files.filter((f) => f.processing_status === "done").length,
  processing: files.filter(
   (f) => f.processing_status === "processing" || f.processing_status === "pending"
  ).length,
  failed: files.filter((f) => f.processing_status === "failed").length,
 };

 return (
  <div className="view-scroll sources-view">
   <header className="view-header">
    <div>
     <span className="eyebrow">Document Repository</span>
     <h1>Evidence Sources</h1>
     <p>
      Manage raw case records, inspect deterministic extraction reports, and monitor local background processing status.
     </p>
    </div>
    <div className="record-state">
     <span className="live-dot" />
     Air-gapped local processing
    </div>
   </header>

   {error && (
    <div className="section-error">
     <AlertTriangle size={16} />
     <span>
      <strong>Sources unavailable</strong>
      {error}
     </span>
    </div>
   )}

   {/* Big Drop Zone Banner */}
   <section
    className={`sources-upload-banner ${dragging ? "is-dragging" : ""}`}
    onDragEnter={(e) => {
     e.preventDefault();
     setDragging(true);
    }}
    onDragOver={(e) => e.preventDefault()}
    onDragLeave={() => setDragging(false)}
    onDrop={drop}
   >
    <div className="upload-banner-content">
     <div className="upload-banner-icon">
      <Upload size={28} />
     </div>
     <div className="upload-banner-text">
      <strong>Import Case Records & Documents</strong>
      <span>
       Drag and drop files here or select record type to parse entities, direct relations, and timeline events locally.
      </span>
      <div className="upload-banner-supported">
       <span>Supported: TXT, MD, CSV, TSV, JSON, FIR, CDR, LOG</span>
      </div>
     </div>
    </div>
    <div className="upload-banner-controls">
     <select
      aria-label="Select source record format"
      value={sourceType}
      onChange={(e) => setSourceType(e.target.value)}
     >
      <option value="other">Narrative / Other Document</option>
      <option value="fir">FIR (First Information Report)</option>
      <option value="cdr">CDR (Call Detail Records)</option>
      <option value="financial">Financial Transaction Record</option>
      <option value="surveillance">Surveillance Log</option>
      <option value="social">Social Media Record</option>
     </select>
     <button
      className="primary-button"
      onClick={() => picker.current?.click()}
      disabled={busyId !== null || importing}
     >
      <FilePlus2 size={16} />
      {importing ? "Importing…" : "Select Local File"}
     </button>
     <input
      ref={picker}
      hidden
      type="file"
      accept=".txt,.md,.log,.csv,.tsv,.json,.fir,.cdr"
      onChange={choose}
     />
    </div>
   </section>

   {/* Summary Counters */}
   <section className="sources-stat-grid">
    <div className="sources-stat-card">
     <Database size={18} />
     <strong>{counts.total}</strong>
     <span>Total Imported</span>
    </div>
    <div className="sources-stat-card">
     <CheckCircle2 size={18} />
     <strong>{counts.done}</strong>
     <span>Processed & Grounded</span>
    </div>
    <div className="sources-stat-card">
     <Clock3 size={18} />
     <strong>{counts.processing}</strong>
     <span>Queued / In Engine</span>
    </div>
    <div className="sources-stat-card">
     <FileWarning size={18} />
     <strong>{counts.failed}</strong>
     <span>Failed Extractions</span>
    </div>
   </section>

   {/* Sources Filter & Listing */}
   <section className="sources-main-table">
    <div className="section-heading">
     <div>
      <span className="eyebrow">Repository Archive</span>
      <h2>Imported Files & Extractions</h2>
     </div>
     <div className="sources-table-filters">
      <div className="search-control">
       <Search size={15} />
       <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Filter documents…"
        aria-label="Filter documents"
       />
      </div>
      <div className="sources-status-filter">
       <Filter size={15} />
       <select
        value={statusFilter}
        onChange={(e) => setStatusFilter(e.target.value)}
        aria-label="Filter by processing status"
       >
        <option value="all">All Statuses</option>
        <option value="done">Processed</option>
        <option value="processing">Processing</option>
        <option value="pending">Queued</option>
        <option value="failed">Failed</option>
       </select>
      </div>
     </div>
    </div>

    {!filteredFiles.length ? (
     <div className="empty-state large">
      <FileText size={32} />
      <strong>
       {files.length
        ? "No sources match the selected filters"
        : "No evidence sources uploaded yet"}
      </strong>
      <p>
       {files.length
        ? "Adjust your search or filter options above."
        : "Import files via the upload area above to start building the evidence graph."}
      </p>
     </div>
    ) : (
     <div className="sources-card-grid">
      {filteredFiles.map((file) => (
       <article key={file.id} className="source-detail-card">
        <div className="source-card-top">
         <div className="source-card-title-group">
          <span className={`status-dot ${file.processing_status}`} />
          <div className="source-card-names">
           <strong title={file.filename}>{file.filename}</strong>
           <small>
            {entityLabel(file.source_type)} · {formatTime(file.uploaded_at)}
           </small>
          </div>
         </div>
         <span className={`status-badge ${file.processing_status}`}>
          {file.processing_status === "done"
           ? "Processed"
           : file.processing_status === "failed"
           ? "Failed"
           : file.processing_status === "pending"
           ? "Queued"
           : "Processing"}
         </span>
        </div>

        {file.processing_status === "failed" && (
         <div className="source-card-error">
          <AlertTriangle size={14} />
          <span>{file.error_message || "Processing failed without an error message."}</span>
         </div>
        )}

        <div className="source-card-metrics">
         <div className="source-metric-pill">
          <span className="metric-val">{file.entity_count ?? 0}</span>
          <span className="metric-lbl">Entities</span>
         </div>
         <div className="source-metric-pill">
          <span className="metric-val">{file.relationship_count ?? 0}</span>
          <span className="metric-lbl">Relations</span>
         </div>
         <div className="source-metric-pill">
          <span className="metric-val">{file.event_count ?? 0}</span>
          <span className="metric-lbl">Events</span>
         </div>
        </div>

        <div className="source-card-footer">
         <button
          className="source-inspect-btn"
          onClick={() => void inspect(file)}
          disabled={file.processing_status !== "done" || busyId === file.id}
         >
          <FileCheck size={14} />
          {busyId === file.id ? "Loading…" : "Inspect Analysis"}
         </button>

         <div className="source-card-actions">
          {file.processing_status === "failed" && (
           <button
            className="icon-button"
            title="Retry extraction"
            onClick={() => void retry(file)}
            disabled={busyId !== null}
           >
            <RefreshCw size={14} />
           </button>
          )}
          <button
           className="icon-button"
           title="Download canonical JSON"
           onClick={() => void download(file)}
           disabled={busyId !== null}
          >
           <Download size={14} />
          </button>
          <button
           className="icon-button danger"
           title="Remove source"
           onClick={() => void remove(file)}
           disabled={busyId !== null || file.processing_status === "processing"}
          >
           <Trash2 size={14} />
          </button>
         </div>
        </div>
       </article>
      ))}
     </div>
    )}
    {files.length<totalFiles&&<div className="sources-load-more"><button className="primary-button" disabled={loading} onClick={()=>void onLoadMore()}>{loading?"Loading…":`Load more (${files.length} of ${totalFiles})`}</button></div>}
   </section>

   {/* Search Queries History */}
   {history.length > 0 && (
    <section className="sources-query-section">
     <div className="section-heading">
      <div>
       <span className="eyebrow">Audit Trail</span>
       <h2>Recent Grounded Searches</h2>
      </div>
     </div>
     <div className="sources-query-list">
      {history.slice(0, 6).map((item) => (
       <div key={item.id} className="sources-query-item">
        <Search size={15} />
        <div className="query-content">
         <strong>{item.query_text}</strong>
         <span>{item.result_summary}</span>
        </div>
        <time>{formatTime(item.created_at)}</time>
       </div>
      ))}
     </div>
    </section>
   )}
  </div>
 );
}

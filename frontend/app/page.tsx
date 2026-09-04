"use client";

import {use,useEffect,useMemo,useRef,useState} from "react";
import {
 Activity,
 CalendarDays,
 Database,
 FilePlus2,
 LayoutDashboard,
 Map as MapIcon,
 PanelRightClose,
 PanelRightOpen,
 RefreshCw,
 Share2,
 ShieldCheck,
 Sparkles,
 TriangleAlert,
 X,
} from "lucide-react";
import {EvidenceMap} from "@/components/graph/evidence-map";
import {Inspector} from "@/components/evidence/inspector";
import {InfluenceView} from "@/components/influence/influence-view";
import {ReviewQueue} from "@/components/review/review-queue";
import {SourceLibrary} from "@/components/sources/source-library";
import {SourcesView} from "@/components/sources/sources-view";
import {TimelineView} from "@/components/timeline/timeline-view";
import {Overview} from "@/components/workspace/overview";
import {useWorkspaceData} from "@/hooks/use-workspace-data";
import {api} from "@/lib/api";
import {selectionKind,shortestPath} from "@/lib/graph";
import {presentEdges,type PathStep} from "@/lib/presentation";
import {completeEvidenceUpload} from "@/lib/upload-flow";
import type {
 CanonicalDocument,
 DocumentAnalysis,
 EntityDetail,
 GraphEdge,
 GraphFilters,
 GraphNode,
 RelationDetail,
 ReviewStatus,
 TimelineEvent,
} from "@/lib/types";

type View = "overview" | "map" | "sources" | "review" | "timeline" | "influence";

const initialFilters: GraphFilters = {
 entityTypes: [],
 predicates: [],
 minConfidence: 0,
 reviewStatus: [],
 dateFrom: "",
 dateTo: "",
 documentId: "",
 depth: 1,
 includeEvents: false,
 includePredictions: false,
 includeRejected: false,
};

const navItems = [
 {id: "overview" as const, label: "Overview", icon: LayoutDashboard},
 {id: "map" as const, label: "Evidence map", icon: MapIcon},
 {id: "sources" as const, label: "Evidence sources", icon: Database},
 {id: "review" as const, label: "Review queue", icon: ShieldCheck},
 {id: "timeline" as const, label: "Timeline", icon: CalendarDays},
 {id: "influence" as const, label: "Influence", icon: Share2},
];

export default function Home({
 searchParams,
}: {
 searchParams: Promise<{view?: string; relation?: string}>;
}) {
 const params = use(searchParams);
 const requestedView = navItems.some((item) => item.id === params.view)
  ? (params.view as View)
  : "overview";
 const requestedRelation = Number(params.relation) || 0;

 const [view, setView] = useState<View>(requestedView);
 const [filters, setFilters] = useState<GraphFilters>(initialFilters);
 const [role, setRole] = useState<"Investigator" | "Viewer">("Investigator");
 const [busy, setBusy] = useState(false);
 const [quickImporting, setQuickImporting] = useState(false);
 const [notice, setNotice] = useState<string | null>(null);
 const [relation, setRelation] = useState<RelationDetail | null>(null);
 const [edge, setEdge] = useState<GraphEdge | null>(null);
 const [edgeRecords, setEdgeRecords] = useState<GraphEdge[]>([]);
 const [entity, setEntity] = useState<EntityDetail | null>(null);
 const [event, setEvent] = useState<TimelineEvent | null>(null);
 const [eventEdges, setEventEdges] = useState<GraphEdge[]>([]);
 const [report, setReport] = useState<DocumentAnalysis | null>(null);
 const [path, setPath] = useState<PathStep[]>([]);
 const [documents, setDocuments] = useState<Map<number, CanonicalDocument>>(
  () => new Map()
 );
 const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
 const [inspectorOpen, setInspectorOpen] = useState(Boolean(requestedRelation));
 const [inspectorWidth, setInspectorWidth] = useState(430);

 const quickPicker = useRef<HTMLInputElement>(null);

 const data = useWorkspaceData(filters,view);

 const reviewClaims = useMemo(
  () =>
   presentEdges(data.allGraph, data.files).filter(
    (item) =>
     item.predicate !== "participant_in" &&
     (Boolean(item.relation_id) || item.information_status === "predicted")
   ),
  [data.allGraph, data.files]
 );

 async function loadDocuments(edges: GraphEdge[] | RelationDetail[]) {
  const ids = [
   ...new Set(
    edges
     .flatMap((item) => item.evidence.map((p) => p.document_id))
     .filter((id) => !documents.has(id))
   ),
  ];
  if (!ids.length) return;
  const results = await Promise.allSettled(ids.map((id) => api.structured(id)));
  setDocuments((previous) => {
   const next = new Map(previous);
   results.forEach((result, index) => {
    if (result.status === "fulfilled") next.set(ids[index], result.value);
   });
   return next;
  });
 }

 useEffect(() => {
  if (!requestedRelation) return;
  let active = true;
  void api
   .relation(requestedRelation)
   .then((detail) => {
    if (!active) return;
    setRelation(detail);
    setSelectedIds(
     new Set([
      String(detail.subject_entity_id),
      String(detail.object_entity_id),
     ])
    );
    setInspectorOpen(true);
    void loadDocuments([detail]);
   })
   .catch((error) => {
    if (active)
     setNotice(
      error instanceof Error
       ? error.message
       : "The requested relation is unavailable."
     );
   });
  return () => {
   active = false;
  };
 }, [requestedRelation]); // eslint-disable-line react-hooks/exhaustive-deps

 function clearContent() {
  setRelation(null);
  setEdge(null);
  setEdgeRecords([]);
  setEntity(null);
  setEvent(null);
  setEventEdges([]);
  setReport(null);
  setPath([]);
 }

 function clearSelection() {
  clearContent();
  setSelectedIds(new Set());
  setInspectorOpen(false);
 }

 async function inspectRelation(id: number, records: GraphEdge[] = []) {
  setBusy(true);
  try {
   const detail = await api.relation(id);
   setRelation(detail);
   setEdge(null);
   setEdgeRecords(records);
   setEntity(null);
   setEvent(null);
   setEventEdges([]);
   setReport(null);
   setPath([]);
   setSelectedIds(
    new Set([
     String(detail.subject_entity_id),
     String(detail.object_entity_id),
    ])
   );
   setInspectorOpen(true);
   void loadDocuments([detail]);
  } catch (e) {
   setNotice(
    e instanceof Error
     ? e.message
     : "The selected relation is no longer available."
   );
  } finally {
   setBusy(false);
  }
 }

 async function inspectEdgeRecords(records: GraphEdge[]) {
  const first = records[0];
  if (!first) return;
  setEdgeRecords(records);
  setSelectedIds(new Set([first.source, first.target]));
  if (first.relation_id) {
   await inspectRelation(first.relation_id, records);
   return;
  }
  setEdge(first);
  setRelation(null);
  setEntity(null);
  setEvent(null);
  setEventEdges([]);
  setReport(null);
  setPath([]);
  setInspectorOpen(true);
  void loadDocuments(records);
 }

 async function focusEntity(id: string) {
  setBusy(true);
  try {
   const detail = await api.entity(Number(id));
   setEntity(detail);
   setRelation(null);
   setEdge(null);
   setEdgeRecords([]);
   setEvent(null);
   setEventEdges([]);
   setReport(null);
   setPath([]);
   setSelectedIds(new Set([id]));
   setInspectorOpen(true);
  } catch (e) {
   setNotice(
    e instanceof Error
     ? e.message
     : "The selected entity is no longer available."
   );
   setSelectedIds(new Set());
  } finally {
   setBusy(false);
  }
 }

 function focusEvent(id: number) {
  const found = data.timeline.find((item) => item.id === id);
  if (!found) {
   setNotice(
    "The graph contains this event, but the event details were not returned by the timeline API."
   );
   return;
  }
  const graphId = `event-${id}`;
  const edges = presentEdges(data.eventGraph, data.files).filter(
   (item) => item.source === graphId || item.target === graphId
  );
  setEvent(found);
  setEventEdges(edges);
  setEntity(null);
  setRelation(null);
  setEdge(null);
  setEdgeRecords([]);
  setReport(null);
  setPath([]);
  setSelectedIds(new Set([graphId]));
  setInspectorOpen(true);
  void loadDocuments(edges);
 }

 async function selectNode(node: GraphNode) {
  const id = String(node.id);
  if (selectionKind(node) === "event") {
   focusEvent(Number(id.replace(/^event-/, "")));
   return;
  }
  if (entity && String(entity.id) !== id) {
   const found = shortestPath(
    presentEdges(data.graph, data.files),
    String(entity.id),
    id
   );
   if (found.length === 1) {
    await inspectEdgeRecords([found[0].edge]);
    return;
   }
   if (found.length > 1) {
    clearContent();
    setPath(found);
    setSelectedIds(new Set([String(entity.id), id]));
    setInspectorOpen(true);
    return;
   }
  }
  await focusEntity(id);
 }

 async function reviewRelation(status: ReviewStatus) {
  if (!relation) return;
  setBusy(true);
  try {
   await api.reviewRelation(relation.id, status);
   setRelation(await api.relation(relation.id));
   data.markDerivedStale();
   if(view==="review")await data.refreshReview();
  } catch (e) {
   setNotice(e instanceof Error ? e.message : "Review could not be saved.");
  } finally {
   setBusy(false);
  }
 }

 async function reviewAlert(id: number, status: ReviewStatus) {
  setBusy(true);
  try {
   await api.reviewAlert(id, status);
   data.markDerivedStale();
   await data.refreshReview();
  } catch (e) {
   setNotice(e instanceof Error ? e.message : "Alert review could not be saved.");
  } finally {
   setBusy(false);
  }
 }

 async function reviewMerge(id: number, approve: boolean) {
  setBusy(true);
  try {
   if (approve) await api.approveMerge(id);
   else await api.rejectMerge(id);
   data.markDerivedStale();
   await data.refreshReview();
  } catch (e) {
   setNotice(e instanceof Error ? e.message : "Merge review could not be saved.");
  } finally {
   setBusy(false);
  }
 }

 async function runPatterns() {
  setBusy(true);
  try {
   await api.runPatterns();
   data.markDerivedStale();
   await data.refreshReview();
  } catch (e) {
   setNotice(e instanceof Error ? e.message : "Pattern analysis failed.");
  } finally {
   setBusy(false);
  }
 }

 async function handleQuickUpload(file?: File) {
  if (!file) return;
  try {
   await completeEvidenceUpload({
    upload:()=>api.upload(file,"other"),setImporting:setQuickImporting,
    onUploaded:data.addUploadedFile,refreshSources:data.scheduleFilesRefresh,
    markDerivedStale:data.markDerivedStale,notify:setNotice,reportError:setNotice,
   });
  } finally {
   if (quickPicker.current) quickPicker.current.value = "";
  }
 }

 function beginResize(pointer: React.PointerEvent) {
  pointer.currentTarget.setPointerCapture(pointer.pointerId);
  const startX = pointer.clientX;
  const start = inspectorWidth;
  const move = (event: PointerEvent) =>
   setInspectorWidth(Math.max(350, Math.min(620, start + (startX - event.clientX))));
  const end = () => {
   window.removeEventListener("pointermove", move);
   window.removeEventListener("pointerup", end);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", end);
 }

 function inspectFromOverview(item: GraphEdge, showMap: boolean) {
  if (showMap) setView("map");
  void inspectEdgeRecords([item]);
 }

 const pendingReviewCount =
  reviewClaims.filter((x) => x.review_status === "unreviewed").length +
  data.merges.filter((x) => x.review_status === "unreviewed").length +
  data.alerts.filter((x) => x.review_status === "unreviewed").length;

 return (
  <main
   className={`workspace ${inspectorOpen ? "inspector-is-open" : ""}`}
   style={{"--inspector-width": `${inspectorWidth}px`} as React.CSSProperties}
  >
   {/* Left Navigation Sidebar */}
   <aside className="left-panel">
    <div className="brand">
     <span className="brand-mark">TP</span>
     <span>
      <strong>Trace Point</strong>
      <small>Evidence Intelligence</small>
     </span>
    </div>

    <nav className="primary-nav" aria-label="Primary views">
     {navItems.map((item) => {
      const Icon = item.icon;
      const count =
       item.id === "review"
        ? pendingReviewCount
        : item.id === "sources"
        ? data.totalFiles
        : 0;

      return (
       <button
        key={item.id}
        className={view === item.id ? "active" : ""}
        onClick={() => setView(item.id)}
        aria-current={view === item.id ? "page" : undefined}
       >
        <Icon size={17} />
        <span>{item.label}</span>
        {item.id === "review" && count > 0 && (
         <b aria-label={`${count} items need review`}>{count}</b>
        )}
        {item.id === "sources" && count > 0 && (
         <span className="nav-source-count">{count}</span>
        )}
       </button>
      );
     })}
    </nav>

    <SourceLibrary
     error={data.errors.files}
     onRefresh={data.scheduleFilesRefresh}
     onUploaded={data.addUploadedFile}
     onGraphStale={data.markDerivedStale}
     onNotice={setNotice}
     onError={setNotice}
    />

   </aside>

   {/* Main Workspace Area */}
   <section className="workspace-main">
    {/* Refined Top Utility Header */}
    <header className="utility-bar">
     <div className="utility-left">
      <div className="case-context-tag">
       <Sparkles size={14} />
       <span>Case: Local Investigation</span>
      </div>
      <div className="safety-note">
       <TriangleAlert size={14} />
       <span>Leads are investigative signals — not proof of guilt.</span>
      </div>
     </div>

     <div className="utility-right">
      <span className="offline-badge">
       <i />
       Local Engine Active
      </span>

      <button
       className="role-button"
       onClick={()=>void data.refreshGraph()}
       disabled={data.loading.graph}
       title="Refresh the evidence graph from current records"
      >
       <RefreshCw size={15}/>
       <span>{data.loading.graph?"Refreshing…":data.stale.graph?"Refresh graph":"Graph current"}</span>
      </button>

      <button
       className="quick-import-button"
       onClick={() => quickPicker.current?.click()}
       disabled={busy||quickImporting}
       title="Quick import evidence record"
      >
       <FilePlus2 size={15} />
       <span>{quickImporting?"Importing…":"Import Evidence"}</span>
      </button>
      <input
       ref={quickPicker}
       hidden
       type="file"
       accept=".txt,.md,.log,.csv,.tsv,.json,.fir,.cdr"
       onChange={(e) => void handleQuickUpload(e.target.files?.[0])}
      />

      <button
       className="role-button"
       onClick={() =>
        setRole((value) => (value === "Investigator" ? "Viewer" : "Investigator"))
       }
       title="Toggle review permissions"
      >
       <ShieldCheck size={15} />
       <span>{role}</span>
      </button>

      <button
       className="icon-button"
       aria-label={inspectorOpen ? "Hide inspector" : "Show inspector"}
       title={inspectorOpen ? "Hide inspector" : "Show inspector"}
       onClick={() => setInspectorOpen((x) => !x)}
      >
       {inspectorOpen ? <PanelRightClose size={17} /> : <PanelRightOpen size={17} />}
      </button>
     </div>
    </header>

    {/* Dynamic View Host */}
    <div className="view-host">
     {view === "overview" ? (
      <Overview
       files={data.files}
       graph={data.allGraph}
       entityCount={
        data.allGraph.nodes.filter((node) => node.node_kind === "entity").length
       }
       timeline={data.timeline}
       merges={data.merges}
       alerts={data.alerts}
       onEvidence={(edge) => inspectFromOverview(edge, false)}
       onMap={(edge) => inspectFromOverview(edge, true)}
      />
     ) : view === "map" ? (
      <EvidenceMap
       graph={data.graph}
       communities={data.communities}
       files={data.files}
       filters={filters}
       setFilters={setFilters}
       loading={data.loading.graph}
       error={data.errors.graph}
       selectedIds={selectedIds}
       onNodeSelect={(node) => void selectNode(node)}
       onEdgeSelect={(records) => void inspectEdgeRecords(records)}
       onClearSelection={clearSelection}
      />
     ) : view === "sources" ? (
      <SourcesView
       files={data.files}
       totalFiles={data.totalFiles}
       loading={data.loading.files}
       history={data.history}
       error={data.errors.files}
       onRefresh={data.scheduleFilesRefresh}
       onUploaded={data.addUploadedFile}
       onGraphStale={data.markDerivedStale}
       onNotice={setNotice}
       onLoadMore={data.loadMoreFiles}
       onInspect={(value) => {
        clearContent();
        setReport(value);
        setInspectorOpen(true);
       }}
       onError={setNotice}
      />
     ) : view === "timeline" ? (
      <TimelineView
       items={data.timeline}
       files={data.files}
       entities={data.influence.items}
       eventGraph={data.eventGraph}
       error={data.errors.timeline}
       onSelectEvent={focusEvent}
      />
     ) : view === "influence" ? (
      <InfluenceView
       influence={data.influence}
       communities={data.communities}
       error={data.errors.influence}
       onSelectEntity={(id) => void focusEntity(id)}
      />
     ) : (
      <ReviewQueue
       claims={reviewClaims}
       merges={data.merges}
       alerts={data.alerts}
       error={data.errors.alerts}
       busy={busy}
       canReview={role === "Investigator"}
       onInspect={(edge) => void inspectEdgeRecords([edge])}
       onMerge={reviewMerge}
       onAlert={reviewAlert}
       onRun={runPatterns}
      />
     )}
    </div>
   </section>

   {/* Contextual Resizable Evidence Inspector */}
   {inspectorOpen && (
    <>
     <div
      className="resize-handle"
      role="separator"
      aria-label="Resize evidence inspector"
      aria-orientation="vertical"
      tabIndex={0}
      onPointerDown={beginResize}
      onKeyDown={(event) => {
       if (event.key === "ArrowLeft")
        setInspectorWidth((x) => Math.min(620, x + 16));
       if (event.key === "ArrowRight")
        setInspectorWidth((x) => Math.max(350, x - 16));
      }}
     />
     <Inspector
      relation={relation}
      edge={edge}
      records={edgeRecords}
      entity={entity}
      event={event}
      eventEdges={eventEdges}
      report={report}
      path={path}
      files={data.files}
      timeline={data.timeline}
      documents={documents}
      busy={busy}
      canReview={role === "Investigator"}
      onReview={(status) => void reviewRelation(status)}
      onClose={() => setInspectorOpen(false)}
      onInspectRelation={(id) => void inspectRelation(id)}
      onSelectEntity={(id) => void focusEntity(id)}
      onSelectEvent={focusEvent}
     />
    </>
   )}

   {/* Toast Notifications */}
   {notice && (
    <div className="toast" role="alert">
     <TriangleAlert size={17} />
     <span>{notice}</span>
     <button onClick={() => setNotice(null)} aria-label="Dismiss message">
      <X size={16} />
     </button>
    </div>
   )}
  </main>
 );
}

"use client";

import {useCallback,useEffect,useMemo,useRef,useState} from "react";
import {
 Background,
 Handle,
 Position,
 ReactFlow,
 type Edge,
 type Node,
 type NodeChange,
 type NodeProps,
 type ReactFlowInstance,
} from "@xyflow/react";
import {
 Activity,
 Building2,
 CalendarRange,
 Car,
 ChevronDown,
 ChevronUp,
 CircleUserRound,
 Crosshair,
 Database,
 Expand,
 Filter,
 Focus,
 MapPin,
 Minus,
 Network,
 Phone,
 Plus,
 RotateCcw,
 Search,
 Smartphone,
 X,
} from "lucide-react";
import {mapFlow} from "@/lib/graph";
import {
 ENTITY_TYPES,
 PREDICATES,
 entityLabel,
 isDirectRecordedRelation,
 predicateLabel,
} from "@/lib/presentation";
import type {
 Community,
 DocumentRecord,
 EntityType,
 GraphData,
 GraphEdge,
 GraphFilters,
 GraphNode,
} from "@/lib/types";

const STORAGE_KEY = "tracepoint_graph_positions_v1";

const iconMap: Partial<Record<EntityType, typeof CircleUserRound>> = {
 person: CircleUserRound,
 phone: Phone,
 vehicle: Car,
 organization: Building2,
 location: MapPin,
 account: Database,
 device: Smartphone,
 date_time: CalendarRange,
};

function EntityNode({
 data,
 selected,
}: NodeProps<
 Node<{
  label: string;
  entityType: EntityType;
  communityId?: number;
  compact?: boolean;
 }>
>) {
 const Icon = iconMap[data.entityType] ?? Database;
 return (
  <div
   className={`map-node entity-node ${data.compact ? "compact" : ""} ${
    selected ? "selected" : ""
   }`}
   style={
    {
     "--community": data.communityId
      ? `var(--community-${(data.communityId - 1) % 6})`
      : "var(--line-strong)",
    } as React.CSSProperties
   }
  >
   <Handle type="target" position={Position.Left} isConnectable={false} />
   <span className="node-icon">
    <Icon size={18} />
   </span>
   <span>
    <small>{entityLabel(data.entityType)}</small>
    <strong title={data.label}>{data.label}</strong>
   </span>
   <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>
 );
}

function EventNode({
 data,
 selected,
}: NodeProps<Node<{label: string; eventType?: string; compact?: boolean}>>) {
 return (
  <div
   className={`map-node event-node ${data.compact ? "compact" : ""} ${
    selected ? "selected" : ""
   }`}
  >
   <Handle type="target" position={Position.Left} isConnectable={false} />
   <span className="node-icon">
    <Activity size={18} />
   </span>
   <span>
    <small>{entityLabel(data.eventType ?? "event")}</small>
    <strong title={data.label}>{data.label}</strong>
   </span>
   <Handle type="source" position={Position.Right} isConnectable={false} />
  </div>
 );
}

const nodeTypes = {entity: EntityNode, event: EventNode};
const toggle = <T,>(items: T[], value: T) =>
 items.includes(value) ? items.filter((x) => x !== value) : [...items, value];
const advancedCount = (f: GraphFilters) =>
 f.entityTypes.length +
 f.predicates.length +
 f.reviewStatus.length +
 (f.minConfidence > 0 ? 1 : 0) +
 (f.includePredictions ? 1 : 0) +
 (f.includeRejected ? 1 : 0);
const initial: GraphFilters = {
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

type Props = {
 graph: GraphData;
 communities: Community[];
 files: DocumentRecord[];
 filters: GraphFilters;
 setFilters: (f: GraphFilters) => void;
 loading: boolean;
 error?: string;
 selectedIds: Set<string>;
 compact?: boolean;
 onNodeSelect: (node: GraphNode) => void;
 onEdgeSelect: (records: GraphEdge[]) => void;
 onClearSelection: () => void;
};

export function EvidenceMap({
 graph,
 communities,
 files,
 filters,
 setFilters,
 loading,
 error,
 selectedIds,
 compact,
 onNodeSelect,
 onEdgeSelect,
 onClearSelection,
}: Props) {
 const [advanced, setAdvanced] = useState(false);
 const [search, setSearch] = useState("");
 const [saved, setSaved] = useState<Map<string, {x: number; y: number}>>(() => {
  if (typeof window === "undefined") return new Map();
  try {
   const raw = localStorage.getItem(STORAGE_KEY);
   if (!raw) return new Map();
   const parsed = JSON.parse(raw);
   return new Map(Object.entries(parsed));
  } catch {
   return new Map();
  }
 });

 const fitted = useRef(false);
 const instance = useRef<ReactFlowInstance | null>(null);

 // Sync saved positions to localStorage
 useEffect(() => {
  if (typeof window === "undefined" || saved.size === 0) return;
  try {
   const obj = Object.fromEntries(saved.entries());
   localStorage.setItem(STORAGE_KEY, JSON.stringify(obj));
  } catch {
   // Storage quota exceeded or unavailable
  }
 }, [saved]);

 const visibleGraph = useMemo(() => {
  const q = search.trim().toLowerCase();
  if (!q) return graph;
  const matches = new Set(
   graph.nodes
    .filter((n) => n.value.toLowerCase().includes(q))
    .map((n) => String(n.id))
  );
  const edges = graph.edges.filter(
   (e) => matches.has(e.source) || matches.has(e.target)
  );
  const ids = new Set([...matches, ...edges.flatMap((e) => [e.source, e.target])]);
  return {
   ...graph,
   nodes: graph.nodes.filter((n) => ids.has(String(n.id))),
   edges,
  };
 }, [graph, search]);

 const mapped = useMemo(
  () => mapFlow(visibleGraph, communities, saved, selectedIds, Boolean(compact)),
  [visibleGraph, communities, saved, selectedIds, compact]
 );

 const nodes = useMemo(
  () =>
   mapped.nodes.map((node) => ({
    ...node,
    selected: selectedIds.has(node.id),
   })),
  [mapped.nodes, selectedIds]
 );

 const onNodesChange = useCallback((changes: NodeChange[]) => {
  const positions = changes.filter(
   (change) => change.type === "position" && change.position
  ) as Array<NodeChange & {id: string; position: {x: number; y: number}}>;
  if (!positions.length) return;
  setSaved((previous) => {
   const next = new Map(previous);
   for (const change of positions) {
    next.set(change.id, change.position);
   }
   return next;
  });
 }, []);

 function resetLayout() {
  setSaved(new Map());
  try {
   localStorage.removeItem(STORAGE_KEY);
  } catch {
   // Ignore storage errors
  }
  requestAnimationFrame(() =>
   instance.current?.fitView({padding: 0.22, duration: 350})
  );
 }

 function resetFilters() {
  setSearch("");
  setAdvanced(false);
  setFilters(initial);
 }

 const selectedSource = files.find(
  (file) => String(file.id) === filters.documentId
 )?.filename;

 const chips = [
  ...(filters.documentId
   ? [
      {
       key: "source",
       label: `Source: ${selectedSource ?? `Document ${filters.documentId}`}`,
       remove: () => setFilters({...filters, documentId: ""}),
      },
     ]
   : []),
  ...(filters.dateFrom
   ? [
      {
       key: "from",
       label: `From ${filters.dateFrom}`,
       remove: () => setFilters({...filters, dateFrom: ""}),
      },
     ]
   : []),
  ...(filters.dateTo
   ? [
      {
       key: "to",
       label: `To ${filters.dateTo}`,
       remove: () => setFilters({...filters, dateTo: ""}),
      },
     ]
   : []),
  ...(filters.includeEvents
   ? [
      {
       key: "events",
       label: "Events shown",
       remove: () => setFilters({...filters, includeEvents: false}),
      },
     ]
   : []),
  ...filters.entityTypes.map((x) => ({
   key: `type-${x}`,
   label: entityLabel(x),
   remove: () =>
    setFilters({
     ...filters,
     entityTypes: toggle(filters.entityTypes, x),
    }),
  })),
  ...filters.predicates.map((x) => ({
   key: `predicate-${x}`,
   label: predicateLabel(x),
   remove: () =>
    setFilters({
     ...filters,
     predicates: toggle(filters.predicates, x),
    }),
  })),
  ...filters.reviewStatus.map((x) => ({
   key: `review-${x}`,
   label: entityLabel(x),
   remove: () =>
    setFilters({
     ...filters,
     reviewStatus: toggle(filters.reviewStatus, x),
    }),
  })),
  ...(filters.minConfidence
   ? [
      {
       key: "confidence",
       label: `At least ${Math.round(filters.minConfidence * 100)}% confidence`,
       remove: () => setFilters({...filters, minConfidence: 0}),
      },
     ]
   : []),
  ...(filters.includeRejected
   ? [
      {
       key: "rejected",
       label: "Rejected claims",
       remove: () => setFilters({...filters, includeRejected: false}),
      },
     ]
   : []),
  ...(filters.includePredictions
   ? [
      {
       key: "predictions",
       label: "Model suggestions",
       remove: () => setFilters({...filters, includePredictions: false}),
      },
     ]
   : []),
 ];

 return (
  <div className="map-view">
   <header className="map-header">
    <div>
     <span className="eyebrow">Interactive evidence network</span>
     <h1>Evidence map</h1>
    </div>
    <div className="map-stats">
     <strong>
      {visibleGraph.nodes.filter((x) => x.node_kind === "entity").length}
     </strong>{" "}
     entities <i />{" "}
     <strong>
      {visibleGraph.edges.filter(isDirectRecordedRelation).length}
     </strong>{" "}
     direct relationships
     {graph.truncated && <span>Result limited</span>}
    </div>
   </header>

   <div className="filter-shell">
    <div className="primary-filters">
     <label className="search-control">
      <Search size={16} />
      <input
       value={search}
       onChange={(e) => setSearch(e.target.value)}
       placeholder="Search entities or events"
       aria-label="Search entities or events"
      />
     </label>
     <label>
      <span>Source document</span>
      <select
       value={filters.documentId}
       onChange={(e) => setFilters({...filters, documentId: e.target.value})}
      >
       <option value="">All sources</option>
       {files.map((file) => (
        <option key={file.id} value={file.id}>
         {file.filename}
        </option>
       ))}
      </select>
     </label>
     <label>
      <span>From date</span>
      <input
       aria-label="From date"
       type="date"
       value={filters.dateFrom}
       onChange={(e) => setFilters({...filters, dateFrom: e.target.value})}
      />
     </label>
     <label>
      <span>To date</span>
      <input
       aria-label="To date"
       type="date"
       value={filters.dateTo}
       onChange={(e) => setFilters({...filters, dateTo: e.target.value})}
      />
     </label>
     <label className="switch-control">
      <input
       type="checkbox"
       checked={filters.includeEvents}
       onChange={(e) =>
        setFilters({...filters, includeEvents: e.target.checked})
       }
      />
      <span />
      Show events
     </label>
     <button className="secondary-button" onClick={resetFilters}>
      <RotateCcw size={15} />
      Reset
     </button>
     <button
      className="secondary-button"
      onClick={() => setAdvanced((x) => !x)}
      aria-expanded={advanced}
     >
      <Filter size={15} />
      Advanced {advancedCount(filters) > 0 && <b>{advancedCount(filters)}</b>}
      {advanced ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
     </button>
    </div>

    {chips.length > 0 && (
     <div className="active-chips" aria-label="Active filters">
      {chips.map((chip) => (
       <button key={chip.key} onClick={chip.remove}>
        {chip.label}
        <X size={13} />
        <span className="sr-only">Remove filter</span>
       </button>
      ))}
     </div>
    )}

    {advanced && (
     <div className="advanced-filters">
      <fieldset>
       <legend>Entity types</legend>
       <div className="checkbox-grid">
        {ENTITY_TYPES.map((type) => (
         <label key={type}>
          <input
           type="checkbox"
           checked={filters.entityTypes.includes(type)}
           onChange={() =>
            setFilters({
             ...filters,
             entityTypes: toggle(filters.entityTypes, type),
            })
           }
          />
          {entityLabel(type)}
         </label>
        ))}
       </div>
      </fieldset>
      <fieldset>
       <legend>Predicates</legend>
       <select
        aria-label="Add predicate filter"
        value=""
        onChange={(e) =>
         e.target.value &&
         setFilters({
          ...filters,
          predicates: toggle(filters.predicates, e.target.value),
         })
        }
       >
        <option value="">Add predicate…</option>
        {PREDICATES.filter(
         (x) => x !== "mentioned_with" && x !== "participant_in"
        ).map((value) => (
         <option key={value} value={value}>
          {predicateLabel(value)}
         </option>
        ))}
       </select>
      </fieldset>
      <fieldset>
       <legend>Confidence</legend>
       <label className="range-control">
        Minimum {Math.round(filters.minConfidence * 100)}%
        <input
         type="range"
         min="0"
         max="1"
         step=".05"
         value={filters.minConfidence}
         onChange={(e) =>
          setFilters({...filters, minConfidence: Number(e.target.value)})
         }
        />
       </label>
      </fieldset>
      <fieldset>
       <legend>Review states</legend>
       <p>
        No selections means <strong>all review states</strong>.
       </p>
       {(["unreviewed", "confirmed", "uncertain"] as const).map((value) => (
        <label key={value}>
         <input
          type="checkbox"
          checked={filters.reviewStatus.includes(value)}
          onChange={() =>
           setFilters({
            ...filters,
            reviewStatus: toggle(filters.reviewStatus, value),
           })
          }
         />
         {entityLabel(value)}
        </label>
       ))}
      </fieldset>
      <fieldset>
       <legend>Additional evidence</legend>
       <label>
        <input
         type="checkbox"
         checked={filters.predicates.includes("mentioned_with")}
         onChange={() =>
          setFilters({
           ...filters,
           predicates: toggle(filters.predicates, "mentioned_with"),
          })
         }
        />
        Co-mentions <small>Same passage; not a factual relationship</small>
       </label>
       <label>
        <input
         type="checkbox"
         checked={filters.includeRejected}
         onChange={(e) =>
          setFilters({...filters, includeRejected: e.target.checked})
         }
        />
        Rejected claims
       </label>
       <label>
        <input
         type="checkbox"
         checked={filters.includePredictions}
         onChange={(e) =>
          setFilters({...filters, includePredictions: e.target.checked})
         }
        />
        Model suggestions
       </label>
      </fieldset>
     </div>
    )}
   </div>

   <div className="graph-stage">
    {error && (
     <div className="graph-error">
      <AlertCircleText text={error} />
     </div>
    )}
    {loading && !graph.nodes.length ? (
     <GraphSkeleton />
    ) : visibleGraph.nodes.length === 0 ? (
     <div className="empty-state graph-empty">
      <Network size={32} />
      <strong>
       {search || chips.length
        ? "No results match the active filters"
        : files.length
        ? "Entities extracted, but no direct relationships"
        : "No evidence map yet"}
      </strong>
      <p>
       {search || chips.length
        ? "Remove a filter or broaden the search."
        : files.length
        ? "Turn on events to inspect participation links, or review the source extraction."
        : "Import a supported record from the source library."}
      </p>
     </div>
    ) : (
     <ReactFlow
      nodes={nodes}
      edges={mapped.edges}
      nodeTypes={nodeTypes}
      nodesDraggable={true}
      nodesConnectable={false}
      elementsSelectable={true}
      selectNodesOnDrag={false}
      panOnDrag={true}
      onNodesChange={onNodesChange}
      onNodeClick={(_, node) => {
       const raw = visibleGraph.nodes.find((item) => String(item.id) === node.id);
       if (raw) onNodeSelect(raw);
      }}
      onEdgeClick={(_, edge: Edge) =>
       onEdgeSelect(((edge.data as {records?: GraphEdge[]})?.records) ?? [])
      }
      onInit={(flow) => {
       instance.current = flow as unknown as ReactFlowInstance;
       if (!fitted.current) {
        requestAnimationFrame(() =>
         requestAnimationFrame(() =>
          void flow.fitView({padding: 0.22, duration: 350})
         )
        );
        fitted.current = true;
       }
      }}
      minZoom={0.2}
      maxZoom={2.0}
      proOptions={{hideAttribution: false}}
     >
      <Background color="#243038" gap={24} size={1} />
     </ReactFlow>
    )}

    <div className="map-controls" aria-label="Map controls">
     <button
      title="Zoom in"
      aria-label="Zoom in"
      onClick={() => void instance.current?.zoomIn({duration: 160})}
     >
      <Plus />
     </button>
     <button
      title="Zoom out"
      aria-label="Zoom out"
      onClick={() => void instance.current?.zoomOut({duration: 160})}
     >
      <Minus />
     </button>
     <button
      title="Fit map"
      aria-label="Fit map"
      onClick={() => void instance.current?.fitView({padding: 0.22, duration: 300})}
     >
      <Focus />
     </button>
     <button title="Reset layout" aria-label="Reset layout" onClick={resetLayout}>
      <Crosshair />
     </button>
     <button
      title="Expand graph depth"
      aria-label="Expand graph depth"
      disabled={filters.depth >= 5}
      onClick={() =>
       setFilters({...filters, depth: Math.min(5, filters.depth + 1)})
      }
     >
      <Expand />
     </button>
    </div>

    {selectedIds.size > 0 && (
     <button className="clear-selection" onClick={onClearSelection}>
      <X size={15} />
      Clear selection
     </button>
    )}

    <div className="map-legend">
     <span>
      <i className="solid" />
      Recorded relation
     </span>
     <span>
      <i className="qualified" />
      Qualified claim
     </span>
     <span>
      <i className="dotted" />
      Co-mention
     </span>
     <span>
      <i className="dashed" />
      Model suggestion
     </span>
    </div>
   </div>
  </div>
 );
}

function GraphSkeleton() {
 return (
  <div className="graph-skeleton" role="status" aria-live="polite">
   <span />
   <span />
   <span />
   <p>Arranging the evidence map…</p>
  </div>
 );
}

function AlertCircleText({text}: {text: string}) {
 return (
  <>
   <Network size={17} />
   <span>
    <strong>Map update failed</strong>
    {text}
    <small>Previously loaded evidence remains visible.</small>
   </span>
  </>
 );
}

"use client";

import {useMemo,useState} from "react";
import {
 Activity,
 AlertTriangle,
 ArrowRight,
 Building2,
 Car,
 CircleUserRound,
 Database,
 Info,
 MapPin,
 Phone,
 Share2,
 Sparkles,
 Users,
} from "lucide-react";
import {entityLabel} from "@/lib/presentation";
import type {
 Community,
 EntityType,
 InfluenceItem,
 InfluenceResponse,
} from "@/lib/types";

const iconMap: Partial<Record<EntityType, typeof CircleUserRound>> = {
 person: CircleUserRound,
 phone: Phone,
 vehicle: Car,
 organization: Building2,
 location: MapPin,
 account: Database,
};

type Props = {
 influence: InfluenceResponse;
 communities: Community[];
 error?: string;
 onSelectEntity: (id: string) => void;
};

export function InfluenceView({
 influence,
 communities,
 error,
 onSelectEntity,
}: Props) {
 const [typeFilter, setTypeFilter] = useState<string>("all");
 const [search, setSearch] = useState("");

 const sortedItems = useMemo(() => {
  let list = [...(influence.items ?? [])];
  if (typeFilter !== "all") {
   list = list.filter((item) => item.type === typeFilter);
  }
  if (search.trim()) {
   const q = search.trim().toLowerCase();
   list = list.filter((item) => item.value.toLowerCase().includes(q));
  }
  return list.sort((a, b) => b.combined_score - a.combined_score);
 }, [influence.items, typeFilter, search]);

 const maxScore = useMemo(() => {
  if (!influence.items?.length) return 1;
  return Math.max(...influence.items.map((i) => i.combined_score), 0.001);
 }, [influence.items]);

 const uniqueTypes = useMemo(() => {
  const set = new Set((influence.items ?? []).map((i) => i.type));
  return Array.from(set);
 }, [influence.items]);

 return (
  <div className="view-scroll influence-view">
   <header className="view-header">
    <div>
     <span className="eyebrow">Structural network metrics</span>
     <h1>Influence & Centrality</h1>
     <p>
      Calculated purely from recorded connections and grounded event participation. High centrality indicates prominent data connectivity, not criminal culpability.
     </p>
    </div>
    <div className="record-state">
     <span className="live-dot" />
     Deterministic Network Engine
    </div>
   </header>

   {error && (
    <div className="section-error">
     <AlertTriangle size={16} />
     <span>
      <strong>Influence computation failed</strong>
      {error}
     </span>
    </div>
   )}

   {/* Summary Cards */}
   <section className="influence-summary-band">
    <div className="influence-stat-card">
     <Sparkles size={18} />
     <strong>{influence.items?.length ?? 0}</strong>
     <span>Analyzed Entities</span>
     <small>Ranked by connection centrality</small>
    </div>
    <div className="influence-stat-card">
     <Share2 size={18} />
     <strong>{communities?.length ?? 0}</strong>
     <span>Identified Clusters</span>
     <small>Dense relationship sub-networks</small>
    </div>
    <div className="influence-stat-card">
     <Activity size={18} />
     <strong>
      {influence.items?.length
       ? (
          influence.items.reduce(
           (acc, curr) => acc + (curr.components?.degree_centrality ?? 0),
           0
          ) / influence.items.length
         ).toFixed(2)
       : "0.00"}
     </strong>
     <span>Mean Centrality</span>
     <small>Average degree across graph</small>
    </div>
   </section>

   {/* Main Content Layout */}
   <div className="influence-grid">
    {/* Left Column: Entity Rankings */}
    <section className="influence-main-section">
     <div className="section-heading">
      <div>
       <span className="eyebrow">Ranked Centrality</span>
       <h2>Entity Influence Rankings</h2>
      </div>
      <div className="influence-controls">
       <input
        type="text"
        placeholder="Filter entities…"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        className="influence-search"
        aria-label="Filter entities"
       />
       <select
        value={typeFilter}
        onChange={(e) => setTypeFilter(e.target.value)}
        aria-label="Filter entity type"
       >
        <option value="all">All types</option>
        {uniqueTypes.map((t) => (
         <option key={t} value={t}>
          {entityLabel(t)}
         </option>
        ))}
       </select>
      </div>
     </div>

     {!sortedItems.length ? (
      <div className="empty-state">
       <Users size={28} />
       <strong>No entities found</strong>
       <p>No entities matched the selected search or filter criteria.</p>
      </div>
     ) : (
      <div className="influence-list">
       {sortedItems.map((item, index) => {
        const Icon = iconMap[item.type] ?? Database;
        const normalized = Math.min(
         100,
         Math.round((item.combined_score / maxScore) * 100)
        );
        return (
         <article
          key={item.entity_id}
          className="influence-row"
          onClick={() => onSelectEntity(String(item.entity_id))}
         >
          <div className="influence-rank">#{index + 1}</div>
          <div className="influence-avatar">
           <Icon size={18} />
          </div>
          <div className="influence-info">
           <div className="influence-title-line">
            <strong title={item.value}>{item.value}</strong>
            <span className="type-badge">{entityLabel(item.type)}</span>
            {item.community_id != null && (
             <span
              className="community-pill"
              style={
               {
                "--comm-color": `var(--community-${(item.community_id - 1) % 6})`,
               } as React.CSSProperties
              }
             >
              Cluster {item.community_id}
             </span>
            )}
           </div>
           <div className="influence-meter-bar">
            <div
             className="influence-meter-fill"
             style={{width: `${Math.max(6, normalized)}%`}}
            />
           </div>
           <div className="influence-meta">
            <span>Score: {item.combined_score.toFixed(3)}</span>
            {Object.entries(item.components ?? {}).map(([key, val]) => (
             <span key={key}>
              {entityLabel(key)}: {typeof val === "number" ? val.toFixed(2) : String(val)}
             </span>
            ))}
           </div>
          </div>
          <button
           className="icon-button"
           aria-label={`Inspect ${item.value}`}
           onClick={(e) => {
            e.stopPropagation();
            onSelectEntity(String(item.entity_id));
           }}
          >
           <ArrowRight size={15} />
          </button>
         </article>
        );
       })}
      </div>
     )}
    </section>

    {/* Right Column: Communities & Formula */}
    <aside className="influence-aside">
     {/* Community Clusters */}
     <div className="aside-card">
      <div className="section-heading">
       <div>
        <span className="eyebrow">Graph Partitioning</span>
        <h2>Community Clusters</h2>
       </div>
       <Share2 size={18} />
      </div>
      {!communities.length ? (
       <p className="muted-copy">
        No dense communities were identified from current relations.
       </p>
      ) : (
       <div className="community-list">
        {communities.map((comm) => (
         <div
          key={comm.community_id}
          className="community-card"
          style={
           {
            "--comm-color": `var(--community-${(comm.community_id - 1) % 6})`,
           } as React.CSSProperties
          }
         >
          <div className="community-header">
           <span className="community-badge">Cluster {comm.community_id}</span>
           <small>{comm.entity_ids.length} members</small>
          </div>
          <p className="community-label">
           {comm.label || `Community #${comm.community_id}`}
          </p>
          <div className="community-members">
           {comm.entity_ids.slice(0, 4).map((eid) => {
            const found = influence.items.find((i) => i.entity_id === eid);
            return (
             <button
              key={eid}
              className="member-tag"
              onClick={() => onSelectEntity(String(eid))}
             >
              {found?.value ?? `Entity ${eid}`}
             </button>
            );
           })}
           {comm.entity_ids.length > 4 && (
            <span className="member-more">
             +{comm.entity_ids.length - 4} more
            </span>
           )}
          </div>
         </div>
        ))}
       </div>
      )}
     </div>

     {/* Formula & Analytical Context */}
     <div className="aside-card">
      <div className="section-heading">
       <div>
        <span className="eyebrow">Computation</span>
        <h2>Metric Basis</h2>
       </div>
       <Info size={18} />
      </div>
      <div className="formula-box">
       <code>
        {influence.formula || "Degree centrality + Co-occurrence weighting"}
       </code>
      </div>
      <p className="aside-explainer">
       Influence scores rank nodes based on their degree of connection within confirmed and observed evidence edges. Weights favor multi-source corroborated relations.
      </p>
      <div className="responsibility-note">
       <strong>Investigative Boundary</strong>
       <p>
        Centrality reflects information volume in the submitted case documents. High scores do not suggest wrongdoing or criminal coordination.
       </p>
      </div>
     </div>
    </aside>
   </div>
  </div>
 );
}

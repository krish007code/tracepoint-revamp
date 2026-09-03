export type EntityType = "person" | "phone" | "vehicle" | "location" | "organization";
export interface DocumentRecord { id:number; filename:string; source_type:string; uploaded_at:string; processing_status:"pending"|"processing"|"done"|"failed"; error_message?:string; content_sha256?:string; structured_ready?:number; entity_count?:number; relationship_count?:number }
export interface GraphNode { id:number; type:EntityType; value:string; first_seen_doc_id:number; degree_centrality:number; betweenness_centrality:number }
export interface GraphEdge { id:number; entity_a_id:number; entity_b_id:number; relationship_type:string; source_doc_id:number; confidence:number }
export interface GraphData { nodes:GraphNode[]; edges:GraphEdge[] }
export interface HistoryRecord { id:number; query_text:string; result_summary:string; matched_entity_ids:number[]; created_at:string }
export interface EntityDetail extends GraphNode { connection_count:number; connections:Array<{id:number;relationship_type:string;source_doc_id:number;confidence:number;connected_entity_id:number;connected_entity_value:string;connected_entity_type:EntityType}>; sources:Array<{id:number;filename:string;source_type:string;uploaded_at:string;context:string;confidence:number}> }
export interface DocumentAnalysis {
  schema_version:string; document_id:number; filename:string; source_type:string;
  overview:{entity_count:number;relationship_count:number;mention_count:number;chunks_analyzed:number|null;average_entity_confidence:number|null};
  entity_breakdown:Partial<Record<EntityType,number>>;
  relationship_breakdown:Array<{relationship_type:string;count:number;average_confidence:number}>;
  key_entities:Array<{id:number;type:EntityType;value:string;connection_count:number;confidence:number;evidence:string}>;
  observations:string[]; review_notes:string[];
}

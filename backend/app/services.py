from __future__ import annotations

import itertools
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Protocol

import networkx as nx
from rapidfuzz.fuzz import ratio

from .audit import AuditLedger
from .errors import UnsupportedFileError


class Extractor(Protocol):
    def extract_entities(self, text: str, source_type: str) -> list[dict[str, Any]]: ...


TEXT_EXTENSIONS = {".txt", ".md", ".log", ".csv", ".tsv", ".json", ".fir", ".cdr"}


def read_text_file(filename: str, content: bytes) -> str:
    extension = Path(filename).suffix.lower()
    if extension not in TEXT_EXTENSIONS:
        raise UnsupportedFileError(
            f"Unsupported file type '{extension or 'none'}'. Supported: {', '.join(sorted(TEXT_EXTENSIONS))}."
        )
    if len(content) > 20 * 1024 * 1024:
        raise UnsupportedFileError("File exceeds the 20 MB local import limit.")
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnsupportedFileError("File is not readable text.")


def infer_source_type(filename: str, requested: str | None) -> str:
    if requested:
        return requested
    extension = Path(filename).suffix.lower()
    if extension in {".fir"} or "fir" in filename.lower():
        return "fir"
    if extension in {".cdr"} or "cdr" in filename.lower():
        return "cdr"
    if any(word in filename.lower() for word in ("bank", "transaction", "financial")):
        return "financial"
    return "other"


def normalize(entity_type: str, value: str) -> str:
    if entity_type == "phone":
        return re.sub(r"\D", "", value)[-10:]
    if entity_type == "vehicle":
        return re.sub(r"[^A-Za-z0-9]", "", value).upper()
    return re.sub(r"[^a-z0-9]", "", value.casefold())


class DocumentProcessor:
    def __init__(self, extractor: Extractor, ledger: AuditLedger):
        self.extractor = extractor
        self.ledger = ledger

    def process(self, connection: sqlite3.Connection, document_id: int,
                evidence: str | dict[str, Any], source_type: str) -> int:
        connection.execute("UPDATE documents SET processing_status='processing', error_message=NULL WHERE id=?", (document_id,))
        if isinstance(evidence, dict) and hasattr(self.extractor, "extract_canonical"):
            extracted = self.extractor.extract_canonical(evidence)  # type: ignore[attr-defined]
        else:
            extracted = self.extractor.extract_entities(str(evidence), source_type)
        entity_ids: list[int] = []
        confidence_by_id: dict[int, float] = {}
        chunk_entities: dict[str, list[int]] = {}
        for item in extracted:
            entity_id = self._resolve_entity(connection, item, document_id)
            connection.execute(
                "INSERT OR IGNORE INTO entity_mentions (entity_id,document_id,context,confidence) VALUES (?,?,?,?)",
                (entity_id, document_id, item["context"], item["confidence"]),
            )
            if entity_id not in entity_ids:
                entity_ids.append(entity_id)
            confidence_by_id[entity_id] = max(confidence_by_id.get(entity_id, 0), item["confidence"])
            chunk_id = str(item.get("_chunk_id", "document"))
            if entity_id not in chunk_entities.setdefault(chunk_id, []):
                chunk_entities[chunk_id].append(entity_id)
        entity_types = {
            row["id"]: row["type"] for row in connection.execute(
                f"SELECT id,type FROM entities WHERE id IN ({','.join('?' for _ in entity_ids)})", entity_ids
            ).fetchall()
        } if entity_ids else {}
        for ids_in_chunk in chunk_entities.values():
            for left, right in itertools.combinations(sorted(ids_in_chunk), 2):
                relationship_type = typed_relationship(entity_types[left], entity_types[right])
                confidence = round(min(confidence_by_id[left], confidence_by_id[right]) * .85, 3)
                connection.execute(
                    "INSERT OR IGNORE INTO relationships (entity_a_id,entity_b_id,relationship_type,source_doc_id,confidence) VALUES (?,?,?,?,?)",
                    (left, right, relationship_type, document_id, confidence),
                )
        analysis = build_document_analysis(connection, document_id, evidence)
        connection.execute(
            "UPDATE documents SET processing_status='done',analysis_json=? WHERE id=?",
            (json.dumps(analysis, ensure_ascii=False), document_id),
        )
        self.ledger.append(connection, "document.processed", "document", document_id,
                           {"entities": len(entity_ids), "source_type": source_type})
        return len(entity_ids)

    @staticmethod
    def _resolve_entity(connection: sqlite3.Connection, item: dict[str, Any], document_id: int) -> int:
        normalized = normalize(item["type"], item["value"])
        exact = connection.execute(
            "SELECT id FROM entities WHERE type=? AND normalized_value=?", (item["type"], normalized)
        ).fetchone()
        if exact:
            return exact["id"]
        candidates = connection.execute("SELECT id, normalized_value FROM entities WHERE type=?", (item["type"],)).fetchall()
        threshold = 90 if item["type"] in {"person", "organization", "location"} else 100
        for candidate in candidates:
            if ratio(normalized, candidate["normalized_value"]) >= threshold:
                return candidate["id"]
        cursor = connection.execute(
            "INSERT INTO entities (type,value,normalized_value,first_seen_doc_id) VALUES (?,?,?,?)",
            (item["type"], item["value"], normalized, document_id),
        )
        return int(cursor.lastrowid)


def typed_relationship(left_type: str, right_type: str) -> str:
    pair = tuple(sorted((left_type, right_type)))
    labels = {
        ("person", "phone"): "person_phone_link",
        ("person", "vehicle"): "person_vehicle_link",
        ("location", "person"): "person_location_link",
        ("organization", "person"): "person_organization_link",
        ("location", "phone"): "phone_location_link",
        ("phone", "phone"): "phone_contact_link",
        ("location", "vehicle"): "vehicle_location_link",
        ("organization", "phone"): "organization_phone_link",
        ("location", "organization"): "organization_location_link",
        ("organization", "vehicle"): "organization_vehicle_link",
    }
    return labels.get(pair, f"{pair[0]}_{pair[1]}_co_mention")


def build_document_analysis(connection: sqlite3.Connection, document_id: int,
                            evidence: str | dict[str, Any]) -> dict[str, Any]:
    entities = connection.execute(
        """SELECT e.id,e.type,e.value,m.context,m.confidence,
           (SELECT COUNT(*) FROM relationships r WHERE r.source_doc_id=? AND (r.entity_a_id=e.id OR r.entity_b_id=e.id)) connection_count
           FROM entity_mentions m JOIN entities e ON e.id=m.entity_id WHERE m.document_id=?
           ORDER BY connection_count DESC,m.confidence DESC,e.value""", (document_id, document_id)
    ).fetchall()
    relationships = connection.execute(
        "SELECT relationship_type,COUNT(*) count,ROUND(AVG(confidence),3) average_confidence FROM relationships WHERE source_doc_id=? GROUP BY relationship_type ORDER BY count DESC",
        (document_id,),
    ).fetchall()
    type_counts: dict[str, int] = {}
    for entity in entities:
        type_counts[entity["type"]] = type_counts.get(entity["type"], 0) + 1
    relationship_count = sum(row["count"] for row in relationships)
    confidences = [row["confidence"] for row in entities if row["confidence"] is not None]
    key_entities = [
        {"id": row["id"], "type": row["type"], "value": row["value"],
         "connection_count": row["connection_count"], "confidence": row["confidence"],
         "evidence": row["context"]}
        for row in entities[:12]
    ]
    chunks = evidence.get("chunks", []) if isinstance(evidence, dict) else []
    observations = [
        f"{len(entities)} distinct entities were grounded in the source evidence.",
        f"{relationship_count} typed co-mention links were constructed from this record.",
    ]
    if key_entities:
        leader = key_entities[0]
        observations.append(
            f"{leader['value']} has the highest within-record connectivity ({leader['connection_count']} links)."
        )
    if type_counts:
        observations.append("Entity coverage: " + ", ".join(f"{count} {kind}" for kind, count in sorted(type_counts.items())) + ".")
    return {
        "schema_version": "tracepoint.analysis.v1",
        "document_id": document_id,
        "overview": {
            "entity_count": len(entities), "relationship_count": relationship_count,
            "mention_count": len(entities), "chunks_analyzed": min(len(chunks), 50) if chunks else None,
            "average_entity_confidence": round(sum(confidences) / len(confidences), 3) if confidences else None,
        },
        "entity_breakdown": type_counts,
        "relationship_breakdown": [dict(row) for row in relationships],
        "key_entities": key_entities,
        "observations": observations,
        "review_notes": [
            "Links represent evidence co-mentions and do not by themselves prove ownership, communication, or criminal association.",
            "Model-extracted names and classifications should be checked against the quoted source context before operational use.",
            "Absence from this analysis means not detected; it does not establish absence from the underlying record.",
        ],
    }


def build_graph(connection: sqlite3.Connection, entity_id: int | None = None) -> dict[str, Any]:
    rows = connection.execute("SELECT id,type,value,first_seen_doc_id,created_at FROM entities").fetchall()
    edge_rows = connection.execute(
        "SELECT id,entity_a_id,entity_b_id,relationship_type,source_doc_id,confidence FROM relationships"
    ).fetchall()
    graph = nx.Graph()
    graph.add_nodes_from(row["id"] for row in rows)
    graph.add_edges_from((row["entity_a_id"], row["entity_b_id"]) for row in edge_rows)
    degree = nx.degree_centrality(graph) if graph else {}
    between = nx.betweenness_centrality(graph) if graph else {}
    allowed = set(graph.nodes)
    if entity_id is not None:
        if entity_id not in graph:
            return {"nodes": [], "edges": []}
        allowed = {entity_id, *graph.neighbors(entity_id)}
    nodes = [{**dict(row), "degree_centrality": round(degree.get(row["id"], 0), 6),
              "betweenness_centrality": round(between.get(row["id"], 0), 6)}
             for row in rows if row["id"] in allowed]
    edges = [dict(row) for row in edge_rows
             if row["entity_a_id"] in allowed and row["entity_b_id"] in allowed]
    return {"nodes": nodes, "edges": edges}


def run_query(connection: sqlite3.Connection, query_text: str) -> tuple[str, list[int]]:
    terms = [term for term in re.findall(r"[\w+.-]+", query_text.casefold()) if len(term) > 1]
    entities = connection.execute("SELECT id,type,value FROM entities ORDER BY value").fetchall()
    matches = [row for row in entities if any(term in row["value"].casefold() for term in terms)]
    if not matches:
        return "No matching entities were found in the current dataset.", []
    ids = [row["id"] for row in matches]
    placeholders = ",".join("?" for _ in ids)
    relation_count = connection.execute(
        f"SELECT COUNT(*) count FROM relationships WHERE entity_a_id IN ({placeholders}) OR entity_b_id IN ({placeholders})",
        (*ids, *ids),
    ).fetchone()["count"]
    labels = ", ".join(f"{row['value']} ({row['type']})" for row in matches[:8])
    suffix = f" and {len(matches) - 8} more" if len(matches) > 8 else ""
    return f"Found {len(matches)} matching entities: {labels}{suffix}. They participate in {relation_count} recorded connections.", ids

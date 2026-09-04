from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _boolean(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    db_path: Path
    upload_dir: Path
    ollama_url: str
    ollama_model: str
    llm_timeout: float
    debug_llm: bool
    llm_chunk_chars: int = 2000
    llm_max_chunks: int = 50
    llm_num_ctx: int = 4096
    llm_num_predict: int = 2048
    chunk_overlap: int = 200
    extractor_backend: str = "hybrid"
    source_reliability_narrative: float = 0.75
    source_reliability_structured: float = 0.98
    graph_default_limit: int = 250
    alert_contact_burst_threshold: int = 5
    alert_shared_identifier_threshold: int = 3
    alert_amount_thresholds: str = "50000,100000"
    isolation_forest_enabled: bool = False
    isolation_forest_min_samples: int = 100
    isolation_forest_contamination: float = 0.05
    influence_weights_json: str = '{"pagerank":0.25,"betweenness":0.2,"weighted_degree":0.15,"closeness":0.1,"coreness":0.1,"relation_diversity":0.08,"source_diversity":0.07,"bridge_score":0.03,"temporal_activity":0.02}'

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=Path(os.getenv("TRACEPOINT_DB_PATH", "./data/tracepoint.db")),
            upload_dir=Path(os.getenv("TRACEPOINT_UPLOAD_DIR", "./data/uploads")),
            ollama_url=os.getenv("TRACEPOINT_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=os.getenv("TRACEPOINT_OLLAMA_MODEL", "phi3"),
            llm_timeout=float(os.getenv("TRACEPOINT_LLM_TIMEOUT", "300")),
            debug_llm=_boolean("TRACEPOINT_DEBUG_LLM"),
            llm_chunk_chars=int(os.getenv("TRACEPOINT_LLM_CHUNK_CHARS", "2000")),
            llm_max_chunks=int(os.getenv("TRACEPOINT_LLM_MAX_CHUNKS", "50")),
            llm_num_ctx=int(os.getenv("TRACEPOINT_LLM_NUM_CTX", "4096")),
            llm_num_predict=int(os.getenv("TRACEPOINT_LLM_NUM_PREDICT", "2048")),
            chunk_overlap=int(os.getenv("TRACEPOINT_CHUNK_OVERLAP", "200")),
            extractor_backend=os.getenv("TRACEPOINT_EXTRACTOR_BACKEND", "hybrid"),
            source_reliability_narrative=float(os.getenv("TRACEPOINT_SOURCE_RELIABILITY_NARRATIVE", ".75")),
            source_reliability_structured=float(os.getenv("TRACEPOINT_SOURCE_RELIABILITY_STRUCTURED", ".98")),
            graph_default_limit=int(os.getenv("TRACEPOINT_GRAPH_DEFAULT_LIMIT", "250")),
            alert_contact_burst_threshold=int(os.getenv("TRACEPOINT_ALERT_CONTACT_BURST_THRESHOLD", "5")),
            alert_shared_identifier_threshold=int(os.getenv("TRACEPOINT_ALERT_SHARED_IDENTIFIER_THRESHOLD", "3")),
            alert_amount_thresholds=os.getenv("TRACEPOINT_ALERT_AMOUNT_THRESHOLDS", "50000,100000"),
            isolation_forest_enabled=_boolean("TRACEPOINT_ISOLATION_FOREST_ENABLED"),
            isolation_forest_min_samples=int(os.getenv("TRACEPOINT_ISOLATION_FOREST_MIN_SAMPLES", "100")),
            isolation_forest_contamination=float(os.getenv("TRACEPOINT_ISOLATION_FOREST_CONTAMINATION", ".05")),
            influence_weights_json=os.getenv("TRACEPOINT_INFLUENCE_WEIGHTS", '{"pagerank":0.25,"betweenness":0.2,"weighted_degree":0.15,"closeness":0.1,"coreness":0.1,"relation_diversity":0.08,"source_diversity":0.07,"bridge_score":0.03,"temporal_activity":0.02}'),
        )

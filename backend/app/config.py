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
    llm_num_predict: int = 1024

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
            llm_num_predict=int(os.getenv("TRACEPOINT_LLM_NUM_PREDICT", "1024")),
        )

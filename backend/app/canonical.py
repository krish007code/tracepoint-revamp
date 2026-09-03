from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CanonicalChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    sequence: int = Field(ge=0)
    start_character: int = Field(ge=0)
    end_character: int = Field(ge=0)
    text: str = Field(min_length=1)


class CanonicalDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["tracepoint.document.v1"]
    document_id: int = Field(ge=1)
    filename: str
    source_type: Literal["fir", "cdr", "financial", "surveillance", "social", "other"]
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: str
    character_count: int = Field(ge=0)
    chunk_count: int = Field(ge=1)
    chunks: list[CanonicalChunk]


def _split(text: str, size: int) -> list[tuple[int, int, str]]:
    results: list[tuple[int, int, str]] = []
    start = 0
    while start < len(text):
        target = min(start + size, len(text))
        end = target
        if target < len(text):
            candidates = [text.rfind("\n\n", start, target), text.rfind(". ", start, target)]
            boundary = max(candidates)
            if boundary > start + size // 2:
                end = boundary + (1 if text[boundary] == "." else 0)
        value = text[start:end].strip()
        if value:
            results.append((start, end, value))
        start = max(end, start + 1)
    return results or [(0, len(text), text.strip() or "[empty document]")]


def build_canonical(document_id: int, filename: str, source_type: str,
                    raw_text: str, chunk_size: int) -> CanonicalDocument:
    chunks = [
        CanonicalChunk(id=f"doc-{document_id}-chunk-{index + 1:04d}", sequence=index,
                       start_character=start, end_character=end, text=text)
        for index, (start, end, text) in enumerate(_split(raw_text, chunk_size))
    ]
    return CanonicalDocument(
        schema_version="tracepoint.document.v1", document_id=document_id,
        filename=filename, source_type=source_type,
        content_sha256=hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
        created_at=datetime.now(UTC).isoformat(), character_count=len(raw_text),
        chunk_count=len(chunks), chunks=chunks,
    )


def write_canonical(document: CanonicalDocument, path: Path) -> None:
    path.write_text(document.model_dump_json(indent=2), encoding="utf-8")


def load_canonical(value: str) -> CanonicalDocument:
    return CanonicalDocument.model_validate(json.loads(value))


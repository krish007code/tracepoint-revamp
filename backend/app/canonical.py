from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CanonicalChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    sequence: int = Field(ge=0)
    start_character: int = Field(ge=0)
    end_character: int = Field(ge=0)
    text: str = Field(min_length=1)

    @model_validator(mode="after")
    def offsets_are_valid(self) -> "CanonicalChunk":
        if self.end_character <= self.start_character:
            raise ValueError("end_character must be after start_character")
        return self


class CanonicalDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["tracepoint.document.v2"]
    document_id: int = Field(ge=1)
    filename: str
    source_type: Literal["fir", "cdr", "financial", "surveillance", "social", "other"]
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: str
    character_count: int = Field(ge=0)
    chunk_size: int = Field(ge=100)
    chunk_overlap: int = Field(ge=0)
    chunk_count: int = Field(ge=1)
    chunks: list[CanonicalChunk]


def _split(text: str, size: int, overlap: int) -> list[tuple[int, int, str]]:
    size = max(100, size)
    overlap = min(max(0, overlap), size - 1)
    results: list[tuple[int, int, str]] = []
    start = 0
    while start < len(text):
        target = min(start + size, len(text))
        end = target
        if target < len(text):
            boundary = max(text.rfind("\n\n", start + size // 2, target), text.rfind(". ", start + size // 2, target))
            if boundary >= 0:
                end = boundary + (1 if text[boundary] == "." else 0)
        raw = text[start:end]
        left_trim = len(raw) - len(raw.lstrip())
        right_trimmed = raw.rstrip()
        actual_start = start + left_trim
        actual_end = start + len(right_trimmed)
        if actual_end > actual_start:
            results.append((actual_start, actual_end, text[actual_start:actual_end]))
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return results or [(0, max(1, len(text)), text or "[empty document]")]


def build_canonical(document_id: int, filename: str, source_type: str, raw_text: str,
                    chunk_size: int, chunk_overlap: int = 200) -> CanonicalDocument:
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    chunks = [CanonicalChunk(
        id=f"{digest[:12]}-{index:04d}-{start}", sequence=index,
        start_character=start, end_character=end, text=value,
    ) for index, (start, end, value) in enumerate(_split(raw_text, chunk_size, chunk_overlap))]
    return CanonicalDocument(
        schema_version="tracepoint.document.v2", document_id=document_id, filename=filename,
        source_type=source_type, content_sha256=digest, created_at=datetime.now(UTC).isoformat(),
        character_count=len(raw_text), chunk_size=max(100, chunk_size),
        chunk_overlap=min(max(0, chunk_overlap), max(100, chunk_size) - 1),
        chunk_count=len(chunks), chunks=chunks,
    )


def write_canonical(document: CanonicalDocument, path: Path) -> None:
    path.write_text(document.model_dump_json(indent=2), encoding="utf-8")


def load_canonical(value: str) -> CanonicalDocument:
    data = json.loads(value)
    if data.get("schema_version") == "tracepoint.document.v1":
        chunks = data.get("chunks", [])
        data.update(schema_version="tracepoint.document.v2", chunk_size=max((len(c.get("text", "")) for c in chunks), default=2000), chunk_overlap=0)
    return CanonicalDocument.model_validate(data)

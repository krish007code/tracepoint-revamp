from __future__ import annotations

from typing import Any, Protocol

from ..domain import ExtractionBundle, ExtractedRelation


class NamedEntityExtractor(Protocol):
    name: str
    version: str
    def extract_canonical(self, document: dict[str, Any]) -> ExtractionBundle: ...


class RelationExtractor(Protocol):
    name: str
    version: str
    def extract_relations(self, evidence: list[dict[str, Any]], mentions: list[dict[str, Any]]) -> list[ExtractedRelation]: ...

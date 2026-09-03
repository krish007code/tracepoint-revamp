from __future__ import annotations

from typing import Any

from ..domain import ExtractedRelation
from ..extraction.deterministic import DeterministicExtractor
from ..extractor import OllamaExtractor


class DeterministicStructuredRelationExtractor:
    name="deterministic-structured-relations";version="2.0.0"
    def extract_document(self,document:dict[str,Any])->list[ExtractedRelation]:return DeterministicExtractor().extract_canonical(document).relations


class OllamaRelationExtractor:
    """Local temperature-zero relation adapter; OllamaExtractor enforces the strict schema and grounding."""
    name="ollama-relation";version="evidence-extraction-v2"
    def __init__(self,extractor:OllamaExtractor):self.extractor=extractor
    def extract_document(self,document:dict[str,Any])->list[ExtractedRelation]:return self.extractor.extract_canonical(document).relations


class FineTunedRelationClassifierAdapter:
    def __init__(self,*_args,**_kwargs):raise RuntimeError("No fine-tuned relation classifier is installed or claimed. Provide reviewed data, local weights, and an evaluated adapter first.")

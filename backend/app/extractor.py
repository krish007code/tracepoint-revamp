from __future__ import annotations

import json
import logging
import re
import socket
import urllib.error
import urllib.request
from typing import Any

from .config import Settings
from .errors import ExtractionError, ModelTimeoutError, ModelUnavailableError

LOGGER = logging.getLogger(__name__)
VALID_TYPES = {"person", "phone", "vehicle", "location", "organization"}
ENTITY_FORMAT = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "maxItems": 12,
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": sorted(VALID_TYPES)},
                    "value": {"type": "string"},
                    "context": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "required": ["type", "value", "context", "confidence"],
            },
        }
    },
    "required": ["entities"],
}

SYSTEM_PROMPT = """You are an entity extraction engine, never a summarizer. Return ONLY one JSON object with an entities array containing at most 12 items. Every entity must match:
{"type":"person|phone|vehicle|location|organization","value":"string","context":"short source excerpt","confidence":0.0}
Normalize phone numbers to digits and vehicle registrations to uppercase. Do not infer facts absent from the text. Never copy values from examples. Generic roles such as appellant, respondent, accused, judge, or court are not entities. Statutes and Acts are not organizations.

Examples:
Text: Raj Kumar called 9876-543-210 near Connaught Place.
Output: {"entities":[{"type":"person","value":"Raj Kumar","context":"Raj Kumar called 9876-543-210","confidence":0.98},{"type":"phone","value":"9876543210","context":"called 9876-543-210","confidence":0.99},{"type":"location","value":"Connaught Place","context":"near Connaught Place","confidence":0.96}]}
Text: Vehicle DL 01 AB 1234 was registered to Acme Logistics.
Output: {"entities":[{"type":"vehicle","value":"DL01AB1234","context":"Vehicle DL 01 AB 1234","confidence":0.99},{"type":"organization","value":"Acme Logistics","context":"registered to Acme Logistics","confidence":0.97}]}
Text: Account holder Meera Shah paid Northstar Traders from Mumbai.
Output: {"entities":[{"type":"person","value":"Meera Shah","context":"Account holder Meera Shah","confidence":0.98},{"type":"organization","value":"Northstar Traders","context":"paid Northstar Traders","confidence":0.96},{"type":"location","value":"Mumbai","context":"from Mumbai","confidence":0.95}]}
"""

SOURCE_HINTS = {
    "fir": "Read narrative sentences carefully; names may appear with aliases and incident locations.",
    "cdr": "Treat each row/field as a call record; focus on caller, callee, location, and subscriber fields.",
    "financial": "Focus on account holders, counterparties, organizations, phones, and transaction locations.",
    "surveillance": "Focus on observed people, vehicles, organizations, phones, and locations.",
    "social": "Focus on handles only when they identify a person or organization; extract explicit real-world entities.",
    "other": "Extract only explicit entities from the supplied text.",
}


class OllamaExtractor:
    def __init__(self, settings: Settings):
        self.settings = settings

    def extract_entities(self, text: str, source_type: str) -> list[dict[str, Any]]:
        if not text.strip():
            return []
        chunks = [(f"chunk-{index + 1:04d}", chunk) for index, chunk in enumerate(self._chunks(text))]
        return self._extract_chunks(chunks, source_type)

    def extract_canonical(self, document: dict[str, Any]) -> list[dict[str, Any]]:
        """Extract from an already validated Trace Point JSON document."""
        chunks = [
            (str(chunk["id"]), str(chunk["text"]))
            for chunk in document["chunks"][:max(1, self.settings.llm_max_chunks)]
        ]
        return self._extract_chunks(chunks, str(document["source_type"]))

    def _extract_chunks(self, chunks: list[tuple[str, str]], source_type: str) -> list[dict[str, Any]]:
        combined: list[dict[str, Any]] = []
        for index, (chunk_id, chunk) in enumerate(chunks, 1):
            evidence = json.dumps({
                "schema_version": "tracepoint.evidence-chunk.v1",
                "chunk_id": chunk_id,
                "source_type": source_type,
                "content": chunk,
            }, ensure_ascii=False, separators=(",", ":"))
            prompt = (
                f"Document type: {source_type}. {SOURCE_HINTS.get(source_type, SOURCE_HINTS['other'])}\n"
                f"Validated evidence JSON, chunk {index} of {len(chunks)}:\n{evidence}\n"
                "Extract at most 12 explicit named entities from this chunk. Do not summarize or repeat entities. Return {\"entities\":[...]} only."
            )
            raw = self._generate(prompt)
            try:
                current = self._validate(self._parse(raw))
            except ExtractionError:
                raw = self._generate(prompt + "\nYour previous response violated the schema. Return ONLY the required entities object.")
                try:
                    current = self._validate(self._parse(raw))
                except ExtractionError as exc:
                    raise ExtractionError(
                        f"Local model returned an invalid entity set for chunk {index} after retry. Raw output: {raw[:2000]}"
                    ) from exc
            current = [entity for entity in current if self._grounded(entity, chunk)]
            for entity in current:
                entity["_chunk_id"] = chunk_id
            combined.extend(current)
        unique: dict[tuple[str, str, str], dict[str, Any]] = {}
        for entity in combined:
            key = (entity.get("_chunk_id", ""), entity["type"], re.sub(r"\W", "", entity["value"].casefold()))
            if key not in unique or entity["confidence"] > unique[key]["confidence"]:
                unique[key] = entity
        return list(unique.values())

    @staticmethod
    def _grounded(entity: dict[str, Any], chunk: str) -> bool:
        """Reject example-copying and other values not present in the source chunk."""
        value = str(entity["value"])
        compact_value = re.sub(r"[^a-z0-9]", "", value.casefold())
        compact_chunk = re.sub(r"[^a-z0-9]", "", chunk.casefold())
        if len(compact_value) < 3 or compact_value not in compact_chunk:
            return False
        if entity["type"] == "organization" and re.search(
            r"\b(act|code|statute|section|constitution|rules?)\b", value, re.I
        ):
            return False
        return True

    def _chunks(self, text: str) -> list[str]:
        size = max(1000, self.settings.llm_chunk_chars)
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
        chunks: list[str] = []
        current = ""
        for paragraph in paragraphs:
            if len(paragraph) > size:
                if current:
                    chunks.append(current); current = ""
                chunks.extend(paragraph[start:start + size] for start in range(0, len(paragraph), size))
            elif current and len(current) + len(paragraph) + 2 > size:
                chunks.append(current); current = paragraph
            else:
                current = f"{current}\n\n{paragraph}" if current else paragraph
        if current:
            chunks.append(current)
        if not chunks:
            chunks = [text[:size]]
        return chunks[:max(1, self.settings.llm_max_chunks)]

    def _generate(self, prompt: str) -> str:
        payload = json.dumps({
            "model": self.settings.ollama_model,
            "system": SYSTEM_PROMPT,
            "prompt": prompt,
            "stream": False,
            "format": ENTITY_FORMAT,
            "options": {
                "temperature": 0,
                "num_ctx": self.settings.llm_num_ctx,
                "num_predict": self.settings.llm_num_predict,
            },
        }).encode()
        request = urllib.request.Request(
            f"{self.settings.ollama_url}/api/generate", data=payload,
            headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.settings.llm_timeout) as response:
                body = json.loads(response.read().decode())
        except (TimeoutError, socket.timeout) as exc:
            raise ModelTimeoutError(
                f"Local model '{self.settings.ollama_model}' exceeded the {self.settings.llm_timeout:.0f}-second chunk timeout. "
                "The document is still safe to retry; increase TRACEPOINT_LLM_TIMEOUT or reduce TRACEPOINT_LLM_CHUNK_CHARS."
            ) from exc
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            raise ExtractionError(f"Ollama rejected the extraction request ({exc.code}): {detail}") from exc
        except (urllib.error.URLError, ConnectionError) as exc:
            if isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout)):
                raise ModelTimeoutError(
                    f"Local model '{self.settings.ollama_model}' exceeded the {self.settings.llm_timeout:.0f}-second chunk timeout. "
                    "The document is still safe to retry; increase TRACEPOINT_LLM_TIMEOUT or reduce TRACEPOINT_LLM_CHUNK_CHARS."
                ) from exc
            raise ModelUnavailableError(
                f"Local Ollama is unavailable at {self.settings.ollama_url}. Start Ollama and ensure model '{self.settings.ollama_model}' is installed."
            ) from exc
        except (json.JSONDecodeError, KeyError) as exc:
            raise ExtractionError("Ollama returned an invalid API response.") from exc
        raw = str(body.get("response", ""))
        if self.settings.debug_llm:
            LOGGER.warning("Raw Ollama response: %s", raw)
        return raw

    @staticmethod
    def _parse(raw: str) -> Any:
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            cleaned = re.sub(r"^\s*```(?:json)?|```\s*$", "", raw.strip(), flags=re.I)
            start, end = cleaned.find("["), cleaned.rfind("]")
            if start >= 0 and end > start:
                try:
                    return json.loads(cleaned[start:end + 1])
                except json.JSONDecodeError:
                    pass
        raise ExtractionError(f"Local model returned invalid JSON. Raw output: {raw[:2000]}")

    @staticmethod
    def _validate(data: Any) -> list[dict[str, Any]]:
        if isinstance(data, dict) and isinstance(data.get("entities"), list):
            data = data["entities"]
        if not isinstance(data, list):
            raise ExtractionError("Local model JSON must be an array of entities.")
        entities = []
        generic_values = {"appellant", "appellants", "respondent", "respondents", "accused", "petitioner", "petitioners", "judge", "court"}
        for index, item in enumerate(data):
            if not isinstance(item, dict) or item.get("type") not in VALID_TYPES or not str(item.get("value", "")).strip():
                raise ExtractionError(f"Invalid entity at index {index}: {item!r}")
            confidence = float(item.get("confidence", 0.5))
            if str(item["value"]).strip().casefold() in generic_values:
                continue
            entities.append({
                "type": item["type"], "value": str(item["value"]).strip(),
                "context": str(item.get("context", ""))[:500],
                "confidence": max(0.0, min(1.0, confidence)),
            })
        return entities


def extract_entities(text: str, source_type: str, settings: Settings | None = None) -> list[dict[str, Any]]:
    return OllamaExtractor(settings or Settings.from_env()).extract_entities(text, source_type)

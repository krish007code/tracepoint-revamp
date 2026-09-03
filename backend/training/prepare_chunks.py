"""Convert full judgments into bounded, provenance-preserving training chunks."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def split_text(text: str, size: int, overlap: int) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        target = min(start + size, len(text))
        end = target
        if target < len(text):
            boundary = max(text.rfind("\n\n", start, target), text.rfind(". ", start, target))
            if boundary > start + size // 2:
                end = boundary + (1 if text[boundary] == "." else 0)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return chunks


def prepare(source: Path, destination: Path, size: int, overlap: int) -> None:
    records = 0
    chunks_written = 0
    with source.open(encoding="utf-8") as incoming, destination.open("w", encoding="utf-8") as outgoing:
        for line in incoming:
            record = json.loads(line)
            records += 1
            chunks = split_text(record["text"], size, overlap)
            for index, chunk in enumerate(chunks):
                entities = [entity for entity in record.get("entities", []) if entity["value"].casefold() in chunk.casefold()]
                output = {
                    "id": f"{record['id']}#chunk-{index + 1:03d}",
                    "parent_id": record["id"], "chunk_index": index,
                    "chunk_count": len(chunks), "source_type": record["source_type"],
                    "text": chunk, "entities": entities, "labels_reviewed": False,
                    "provenance": record["provenance"],
                }
                outgoing.write(json.dumps(output, ensure_ascii=False) + "\n")
                chunks_written += 1
    print({"source_records": records, "training_chunks": chunks_written,
           "max_characters": size, "output": str(destination)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("training_data/annotation_queue.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("training_data/training_chunks.jsonl"))
    parser.add_argument("--size", type=int, default=2000)
    parser.add_argument("--overlap", type=int, default=200)
    args = parser.parse_args()
    if args.overlap < 0 or args.overlap >= args.size:
        parser.error("overlap must be non-negative and smaller than size")
    prepare(args.source, args.output, args.size, args.overlap)

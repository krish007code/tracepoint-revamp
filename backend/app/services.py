from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from .errors import UnsupportedFileError
from .processing import DocumentProcessor, build_document_analysis
from .resolution import normalize

TEXT_EXTENSIONS={".txt",".md",".log",".csv",".tsv",".json",".fir",".cdr"}


def read_text_file(filename:str,content:bytes)->str:
    extension=Path(filename).suffix.lower()
    if extension not in TEXT_EXTENSIONS:raise UnsupportedFileError(f"Unsupported file type '{extension or 'none'}'. Supported: {', '.join(sorted(TEXT_EXTENSIONS))}.")
    if len(content)>20*1024*1024:raise UnsupportedFileError("File exceeds the 20 MB local import limit.")
    for encoding in ("utf-8-sig","utf-8","cp1252"):
        try:return content.decode(encoding)
        except UnicodeDecodeError:continue
    raise UnsupportedFileError("File is not readable text.")


def infer_source_type(filename:str,requested:str|None)->str:
    if requested:return requested
    lower=filename.casefold();extension=Path(filename).suffix.lower()
    if extension==".fir" or "fir" in lower:return "fir"
    if extension==".cdr" or "cdr" in lower:return "cdr"
    if any(word in lower for word in ("bank","transaction","financial")):return "financial"
    if "surveillance" in lower:return "surveillance"
    return "other"


def run_query(connection:sqlite3.Connection,query_text:str)->tuple[str,list[int]]:
    terms=[term for term in re.findall(r"[\w+@.-]+",query_text.casefold()) if len(term)>1]
    rows=connection.execute("SELECT id,type,canonical_value value FROM entities ORDER BY canonical_value").fetchall();matches=[r for r in rows if any(t in r["value"].casefold() for t in terms)]
    if not matches:return "No matching entities were found in the current dataset.",[]
    ids=[r["id"] for r in matches];marks=",".join("?" for _ in ids);count=connection.execute(f"SELECT COUNT(*) FROM relations WHERE subject_entity_id IN ({marks}) OR object_entity_id IN ({marks})",(*ids,*ids)).fetchone()[0]
    labels=", ".join(f"{r['value']} ({r['type']})" for r in matches[:8]);return f"Found {len(matches)} matching entities: {labels}. They participate in {count} evidence-backed relations.",ids


def build_graph(connection:sqlite3.Connection,entity_id:int|None=None):
    from .domain import GraphFilters
    from .graph.service import build_graph as graph_builder
    return graph_builder(connection,GraphFilters(entity_id=entity_id))

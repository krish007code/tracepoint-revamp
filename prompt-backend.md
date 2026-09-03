# Prompt: Backend & Database Build (Trace Point)

You are building the backend for **Trace Point**, an offline AI-powered
criminal network analysis tool. This backend serves a Next.js frontend
(see the frontend's `agent.md` for the API contract it expects) and
calls a separate local LLM extraction module (see `prompt-llm.md` /
that module's own docs — do not reimplement extraction logic here,
call into it).

## Constraints
- **Fully offline.** No external API calls, no telemetry, no calls to
  any hosted service. Everything runs on the user's machine.
- **No API keys anywhere.**
- Data lives in a **single SQLite file**, in a directory the user
  chooses (don't hardcode a path — accept it via config/env at startup,
  with a sensible default like `./tracepoint.db`).
- Serve on `localhost` only (e.g. `127.0.0.1:8000`), not `0.0.0.0`.

## Stack
FastAPI + SQLite (via `sqlite3` or SQLAlchemy — SQLAlchemy is fine if it
stays a thin layer, don't over-engineer this into a multi-service ORM
setup) + NetworkX for graph analytics.

## Database schema
Build these tables (adjust field names as needed, but keep this shape):

- **documents**: `id`, `filename`, `source_type` (fir / cdr / financial /
  surveillance / social / other), `raw_text`, `uploaded_at`,
  `processing_status` (pending / processing / done / failed)
- **entities**: `id`, `type` (person / phone / vehicle / location /
  organization), `value` (the normalized name/number), `first_seen_doc_id`,
  `created_at`
- **relationships**: `id`, `entity_a_id`, `entity_b_id`,
  `relationship_type`, `source_doc_id`, `confidence` (0-1, optional),
  `created_at`
- **queries**: `id`, `query_text`, `result_summary`, `created_at` — backs
  the frontend's "history" feed

## Endpoints to implement
- `POST /files` — accept a file upload, store it, create a `documents`
  row with `processing_status = pending`, kick off extraction
  (synchronously or via a background task — pick one and be consistent),
  return the document record.
- `GET /files` — list all documents with their current status.
- `POST /query` — accept `{ query_text }`, run it against the current
  entity/relationship data (this can call the LLM module for
  natural-language interpretation, or do simple keyword/entity matching
  first and upgrade later), store the result in `queries`, return the
  result summary.
- `GET /graph` — return `{ nodes, edges }` for the full current dataset,
  or filtered by an optional `entity_id` query param (return just that
  entity's neighborhood). Compute degree/betweenness centrality with
  NetworkX and include it on each node.
- `GET /entities/{id}` — return full detail for one entity: its
  attributes, all connections, and the source documents it appears in.
- `GET /history` — return past `queries` rows, most recent first.

## Extraction flow
When a document finishes uploading:
1. Call the LLM extraction module (see `prompt-llm.md`) with the raw
   text, get back structured entities.
2. Insert new entities (dedupe against existing ones using fuzzy name
   matching — don't create "Raj Kumar" and "Rajkumar" as separate nodes;
   use `rapidfuzz` with a reasonable similarity threshold).
3. Build relationships from co-occurrence within the same document (two
   entities mentioned in the same FIR/CDR/record get an edge) — this
   part is deterministic, not LLM-based.
4. Update `processing_status` to `done` (or `failed` with a reason if
   extraction errored — don't silently swallow failures).

## Error handling
Return clear error responses (`{ "error": "..." }` with an appropriate
status code) for: unsupported file types, extraction failures, and a
local model that isn't running/reachable — the frontend needs to
distinguish "no results" from "something broke."

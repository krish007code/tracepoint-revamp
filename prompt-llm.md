# Prompt: LLM Extraction Module (Trace Point)

You are building the local LLM extraction module for **Trace Point**.
This module is called by the backend (see `prompt-backend.md`) — it does
not touch the database or serve HTTP itself. It takes raw document text
in, and returns structured entities out.

## Constraints
- **Fully offline.** Uses a local Ollama instance only
  (`http://localhost:11434`), never a hosted LLM API.
- No API keys.
- Must degrade gracefully if Ollama isn't running: raise a clear,
  specific error the backend can catch and surface (see
  `prompt-backend.md`'s error handling section) — don't let this hang
  or fail silently.

## Interface
Expose a single function, roughly:
```python
def extract_entities(text: str, source_type: str) -> list[dict]:
    """
    Returns a list of entities, each like:
    {
        "type": "person" | "phone" | "vehicle" | "location" | "organization",
        "value": str,          # normalized value, e.g. "9876543210" not "9876-543-210"
        "context": str,        # short surrounding text snippet, for traceability
        "confidence": float,   # 0-1, model's own estimate or a heuristic
    }
    """
```

## Model choice
Use `phi3` as the default model, with a config option to swap in
another local model (`qwen2.5:7b`, `llama3.1:8b`) when needed. Don't
hardcode the model name deep in the extraction logic — read it from
config so it's a one-line change.

## Prompting approach
- Use a strict system prompt that demands **JSON-only output**, no
  preamble, no markdown code fences, matching an explicit schema you
  provide in the prompt.
- Include 2-3 few-shot examples in the prompt covering each entity type
  you expect to see (a person's name, a phone number, a vehicle
  registration, a location, an organization) — local models are far more
  reliable with concrete examples than with a schema description alone.
- Tailor extraction hints slightly by `source_type`: an FIR is narrative
  text (extract from sentences), a CDR is closer to structured data
  (extract from consistent fields), a financial record likewise — the
  prompt should adjust expectations accordingly rather than using one
  generic prompt for every source type.

## Reliability — this is the highest-risk part of the whole system
Local models are inconsistent about pure JSON output. Build in:
1. **Strict parsing first** — try `json.loads()` on the raw response.
2. **Repair fallback** — if that fails, strip markdown fences / leading
   text and retry once.
3. **Retry with a stricter reminder** — if still failing, re-prompt once
   with an added line like "Respond with ONLY the JSON array, nothing
   else" before giving up.
4. **Fail loudly, not silently** — if all of the above fail, raise an
   error with the raw model output attached, so it's debuggable, rather
   than returning an empty list that looks like "no entities found."

Log every raw model response during development (behind a debug flag)
so extraction quality can be checked by hand against your test
documents — don't tune this blind.

## Testing
Before this module is wired into the backend, test it standalone against
3-4 sample documents of each source type (FIR narrative, CDR-style
record, financial record) and manually verify the extracted entities are
correct — this is called out as the highest-risk step in the overall
project walkthrough, so don't skip isolated testing to save time.

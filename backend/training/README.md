# Trace Point training corpus

`collect_cases.py` creates a reproducible 100-document corpus from the CC BY 4.0 Indian Supreme Court Judgments dataset hosted by the Registry of Open Data on AWS.

Run from `backend`:

```powershell
python training/collect_cases.py --limit 100 --year 2025
```

Outputs:

- `training_data/cases/*.pdf`: original public judgments.
- `training_data/cases/*.txt`: locally extracted text.
- `training_data/raw_metadata/*.json`: original provenance records.
- `training_data/manifest.csv`: source URLs, hashes, licence, and review status.
- `training_data/annotation_queue.jsonl`: annotation-ready records with weak party/judge labels.
- `training_data/training_chunks.jsonl`: bounded 2,000-character contexts for review and later fine-tuning.

Regenerate bounded contexts with:

```powershell
python training/prepare_chunks.py --size 2000 --overlap 200
```

## Important limitation

These are judgments, not FIRs or CDRs. They are useful for Indian criminal-case language, people, parties, and organizations, but contain very few phone or vehicle examples. The generated entities are weak labels and have `labels_reviewed: false`; do not treat them as a gold fine-tuning set until a human reviewer corrects them. A production extractor should combine this corpus with reviewed FIR, CDR, financial, vehicle, and phone examples.

The corpus is attributed to the Indian Supreme Court Judgments dataset by Dattam Labs contributors and remains governed by CC BY 4.0.

## Reviewed annotation programme

Use `schemas/annotation.schema.json` for new annotations. Required tasks are reviewed entity spans, aliases and same-entity pairs, different-entity hard negatives, directed relations, no-relation and negated examples, evidence passages, events and participant roles, and investigator-reviewed alert outcomes.

Assign train/validation/test splits by `case_group` or document ID. Never randomly split chunks from the same judgment across partitions. The current `labels_reviewed: false` examples must never be relabelled as gold without an actual human decision.

After exporting reviewed application data with `python -m app.exports.training`, run:

```powershell
python training/validate_dataset.py data/reviewed_exports/*.jsonl
```

The validator reports missing provenance, overlapping case groups, invalid offsets, unsupported labels, duplicates, class imbalance, and unreviewed records presented as gold.

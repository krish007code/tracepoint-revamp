# Future local ML and GNN interfaces

Trace Point deliberately begins with evidence extraction, deterministic rules, and transparent graph metrics. It does not train on the current weak labels.

## Data gates

Before training, collect human-reviewed entity spans, aliases, same-entity pairs, different-entity hard negatives, directed relations, no-relation and negated examples, evidence sentences, n-ary events/roles, and alert outcomes. Split by case/document—not chunk—and use temporal splits for future-edge evaluation.

Run `training/validate_dataset.py` before treating an export as gold. It detects missing provenance, split overlap, invalid offsets, unsupported labels, duplicates, severe class imbalance, and unreviewed-gold mistakes.

## Planned adapters

- mDeBERTa or XLM-R directed relation and entity-pair classification.
- `sentence-transformers/paraphrase-multilingual-mpnet-base-v2` for candidate ranking, installed manually to a local path.
- GraphSAGE for node representation, R-GCN for typed relations, and Temporal Graph Networks for time-aware ranking.
- Supervised alert ranking trained only from investigator outcomes.

Each adapter must implement the existing extraction/resolution/relation protocol, report model name/version and calibration, retain provenance, and fail visibly when local weights are unavailable. Predicted relations remain in `predicted_relations`; they never become observed or confirmed automatically.

## Evaluation

- Entity extraction: exact-span precision/recall/F1, type and source-type F1.
- Resolution: pair P/R/F1, B-cubed cluster P/R/F1, false-merge and false-split rates.
- Relations: micro/macro and per-predicate F1, direction accuracy, evidence P/R, negation accuracy, Brier calibration.
- Alerts: investigator-confirmed precision@K, false-positive rate, review yield, time saved, and per-type calibration.
- Graph ranking: held-out future-edge ranking only, temporal splits, and explicit leakage audits.

The `app/evaluation` package supplies foundational span, classification, B-cubed, and Brier functions. Domain-specific evaluation runners should be added only with reviewed datasets.

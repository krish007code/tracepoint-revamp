import json

from app.evaluation import bcubed,brier_score,classification_metrics,span_metrics
from training.validate_dataset import validate


def test_evaluation_metrics_are_transparent():
    spans=span_metrics([(0,4,"person"),(9,19,"phone")],[(0,4,"person")])
    assert spans["precision"]==1 and spans["recall"]==.5 and "person" in spans["per_type"]
    pairs=classification_metrics(["SAME_ENTITY","DIFFERENT_ENTITY"],["SAME_ENTITY","SAME_ENTITY"])
    assert pairs["f1"]<1 and pairs["macro_f1"]<1
    clusters=bcubed({"a":"1","b":"1","c":"2"},{"a":"x","b":"x","c":"y"})
    assert clusters["f1"]==1
    assert brier_score([.9,.2],[1,0])<.1


def test_dataset_validator_rejects_unreviewed_and_missing_provenance(tmp_path):
    path=tmp_path/"invalid.jsonl";path.write_text(json.dumps({"task":"ner","reviewed":False,"text":"Asha","spans":[{"start":0,"end":9,"label":"person"}]})+"\n",encoding="utf-8")
    errors=validate([path]);assert any("missing provenance" in x for x in errors);assert any("cannot be gold" in x for x in errors);assert any("invalid span" in x for x in errors)

import pytest
from pydantic import ValidationError

from app.canonical import CanonicalDocument, build_canonical


def test_canonical_document_is_bounded_and_strict():
    document = build_canonical(7, "case.fir", "fir", "A sentence. " * 500, 1000)
    payload = document.model_dump(mode="json")
    assert payload["schema_version"] == "tracepoint.document.v2"
    assert payload["chunk_count"] == len(payload["chunks"])
    assert all(len(chunk["text"]) <= 1000 for chunk in payload["chunks"])
    assert payload["chunk_overlap"] == 200
    assert all(chunk["text"] == ("A sentence. " * 500)[chunk["start_character"]:chunk["end_character"]] for chunk in payload["chunks"])
    payload["unexpected"] = True
    with pytest.raises(ValidationError):
        CanonicalDocument.model_validate(payload)

import pytest

from app.config import Settings
from app.errors import ExtractionError, ModelTimeoutError
from app.extractor import OllamaExtractor


def test_parser_repairs_fenced_json():
    result = OllamaExtractor._parse('Here is the result:\n```json\n[{"type":"person","value":"A"}]\n```')
    assert result == [{"type": "person", "value": "A"}]
    obj_result = OllamaExtractor._parse('```json\n{"entities":[{"type":"person","value":"A"}]}\n```')
    assert obj_result == {"entities": [{"type": "person", "value": "A"}]}
    truncated = OllamaExtractor._parse('{"entities":[{"type":"person","value":"A"}]')
    assert truncated == {"entities": [{"type": "person", "value": "A"}]}


def test_validation_fails_loudly():
    with pytest.raises(ExtractionError):
        OllamaExtractor._validate([{"type": "unknown", "value": "A"}])


def test_summary_object_is_not_mistaken_for_entities():
    with pytest.raises(ExtractionError):
        OllamaExtractor._validate({"text": "This is a summary, not extraction output."})


def test_hallucinated_and_statute_entities_are_rejected():
    assert OllamaExtractor._grounded({"type": "person", "value": "Raj Kumar"}, "Raj Kumar called")
    assert not OllamaExtractor._grounded({"type": "location", "value": "Mumbai"}, "Raj Kumar called")
    assert not OllamaExtractor._grounded({"type": "organization", "value": "Evidence Act"}, "The Evidence Act applies")


def test_long_documents_are_split_on_paragraphs(tmp_path):
    settings = Settings(tmp_path / "x.db", tmp_path, "http://127.0.0.1:11434", "test", 1, False, 1000, 3)
    chunks = OllamaExtractor(settings)._chunks(("A" * 700 + "\n\n") * 5)
    assert len(chunks) == 3
    assert all(len(chunk) <= 1000 for chunk in chunks)


def test_timeout_is_not_reported_as_unavailable(tmp_path, monkeypatch):
    settings = Settings(tmp_path / "x.db", tmp_path, "http://127.0.0.1:11434", "phi3", 2, False)
    extractor = OllamaExtractor(settings)
    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(ModelTimeoutError, match="2-second chunk timeout"):
        extractor._generate("test")

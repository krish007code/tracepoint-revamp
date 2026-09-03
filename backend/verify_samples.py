"""Manual local-model quality check: run from backend after starting Ollama."""
from pathlib import Path

from app.config import Settings
from app.extractor import OllamaExtractor


for path in sorted((Path(__file__).parent / "samples").iterdir()):
    source_type = path.stem.split("-")[0]
    print(f"\n--- {path.name} ---")
    for entity in OllamaExtractor(Settings.from_env()).extract_entities(path.read_text(), source_type):
        print(entity)


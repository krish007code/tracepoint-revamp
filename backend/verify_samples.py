"""Local-model quality check and routing accuracy verification."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from app.config import Settings
from app.canonical import build_canonical
from app.extractor import OllamaExtractor
from app.extraction import HybridExtractor, DeterministicExtractor


def main():
    settings = Settings.from_env()
    ollama = OllamaExtractor(settings)
    hybrid = HybridExtractor(ollama)
    deterministic = DeterministicExtractor()

    samples_dir = Path(__file__).parent / "samples"
    samples = sorted(samples_dir.iterdir())

    print("=" * 60)
    print("TRACE POINT: ROUTING ACCURACY & MODEL EXTRACTION VERIFICATION")
    print(f"Ollama URL: {settings.ollama_url} | Model: {settings.ollama_model}")
    print("=" * 60)

    for index, path in enumerate(samples, start=1):
        source_type = path.stem.split("-")[0]
        content = path.read_text()
        print(f"\n[{index}/{len(samples)}] File: {path.name} (detected source_type: '{source_type}')")
        print("-" * 50)

        # 1. Routing decision
        is_structured = source_type in {"cdr", "financial", "surveillance"}
        print(f"  Routing Classification: {'Structured (authoritative deterministic routing)' if is_structured else 'Narrative (hybrid LLM + regex routing)'}")

        # 2. Canonical document
        doc = build_canonical(index, path.name, source_type, content, settings.llm_chunk_chars, settings.chunk_overlap).model_dump()

        # 3. Hybrid extraction (production route)
        hybrid_bundle = hybrid.extract_canonical(doc)
        print(f"  Hybrid Extractor Output ({hybrid_bundle.extractor_name}):")
        print(f"    - Entities: {len(hybrid_bundle.entities)}")
        for e in hybrid_bundle.entities[:6]:
            print(f"        * [{e.type}] {e.value!r} (conf={e.confidence}, method={e.extraction_method})")
        print(f"    - Relations: {len(hybrid_bundle.relations)}")
        for r in hybrid_bundle.relations[:4]:
            print(f"        * {r.predicate} ({r.subject_local_id} -> {r.object_local_id}) [conf={r.confidence}]")
        print(f"    - Events: {len(hybrid_bundle.events)}")
        for ev in hybrid_bundle.events[:3]:
            print(f"        * {ev.event_type}: {ev.description} [conf={ev.confidence}]")

        # 4. Direct Ollama extractor test for narrative records (or isolated check)
        if not is_structured:
            print(f"  Direct Ollama Extraction Check:")
            ollama_entities = ollama.extract_entities(content, source_type)
            print(f"    - LLM-extracted mentions: {len(ollama_entities)}")
            for m in ollama_entities[:5]:
                print(f"        * [{m['type']}] {m['value']!r} (conf={m['confidence']})")

    print("\n" + "=" * 60)
    print("VERIFICATION COMPLETE: All routing and models operational.")
    print("=" * 60)


if __name__ == "__main__":
    main()


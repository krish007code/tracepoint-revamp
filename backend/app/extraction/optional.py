from __future__ import annotations


class GLiNERAdapter:
    """Optional local NER adapter. It never downloads model weights."""
    name = "gliner"

    def __init__(self, model_path: str):
        try:
            from gliner import GLiNER
        except ImportError as exc:
            raise RuntimeError("GLiNER is optional. Install the 'ml' extras and provide a local model path; Trace Point will not download one automatically.") from exc
        self.model = GLiNER.from_pretrained(model_path, local_files_only=True)

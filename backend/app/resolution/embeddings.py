class MultilingualEmbeddingAdapter:
    """Optional local sentence-transformer adapter; no weights are downloaded."""
    def __init__(self,model_path:str):
        try: from sentence_transformers import SentenceTransformer
        except ImportError as exc: raise RuntimeError("Sentence embeddings are optional. Install ML extras and provide a local model path.") from exc
        self.model=SentenceTransformer(model_path,local_files_only=True)


class EntityPairClassifier:
    def classify(self,features:dict)->str:
        score=float(features.get("score",0)); return "SAME_ENTITY" if score>=.95 else "DIFFERENT_ENTITY" if score<.55 else "UNCERTAIN"

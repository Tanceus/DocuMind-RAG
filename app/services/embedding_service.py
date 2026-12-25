import hashlib
import math
import re


class HashingEmbedder:
    """Deterministic bag-of-words vectors for tests and offline demos.

    Shared words land in the same dimensions, so lexical overlap ranks higher.
    Production uses SentenceTransformerEmbedder instead.
    """

    max_tokens = 254

    def __init__(self, dim: int = 384):
        self.dim = dim

    def count_tokens(self, text: str) -> int:
        return len(re.findall(r"\w+|[^\w\s]", text))

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]

    def warmup(self) -> None:
        return None

    def _one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        if not tokens:
            return vector
        for token in tokens:
            digest = hashlib.sha256(token.encode()).digest()
            index = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[index] += sign
        return _normalize(vector)


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, dim: int):
        self.model_name = model_name
        self.dim = dim
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vectors = model.encode(texts, normalize_embeddings=True)
        result = [list(map(float, row)) for row in vectors]
        for row in result:
            if len(row) != self.dim:
                raise ValueError(f"expected embedding dimension {self.dim}, got {len(row)}")
        return result

    @property
    def max_tokens(self) -> int:
        """Longer text is cut by the model without an error. Two tokens are its own markers."""
        return self._load().max_seq_length - 2

    def count_tokens(self, text: str) -> int:
        return len(self._load().tokenizer.encode(text, add_special_tokens=False, verbose=False))

    def warmup(self) -> None:
        self.embed(["warmup"])


def build_embedder(settings):
    if settings.embedding_backend == "hashing":
        return HashingEmbedder(settings.embedding_dim)
    if settings.embedding_backend == "sentence_transformers":
        return SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_dim)
    raise ValueError(f"unknown embedding backend: {settings.embedding_backend}")


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]

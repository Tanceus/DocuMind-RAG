"""Reorder search results with a small cross-encoder that runs on the CPU.

It reads the question and a chunk together, which is slower than comparing vectors
but more exact. If it cannot load or run, search keeps its own order.
"""

import logging
import math
import threading
from dataclasses import replace

from app.services.retrieval_service import RetrievedChunk

logger = logging.getLogger("documind")


class CrossEncoderReranker:
    def __init__(self, model_name: str, revision: str):
        self.model_name = model_name
        self.revision = revision
        self._model = None
        self._failed = False
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder

                self._model = CrossEncoder(self.model_name, revision=self.revision, device="cpu", max_length=512)
        return self._model

    def _predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        from torch.nn import Identity

        return [float(value) for value in self._load().predict(pairs, activation_fn=Identity(), show_progress_bar=False)]

    def warmup(self) -> None:
        self.rerank("warmup", [RetrievedChunk("", "", "", 0, "warmup", 0.0)])

    def rerank(self, question: str, hits: list[RetrievedChunk]) -> list[RetrievedChunk]:
        """Best first, with a 0 to 1 rerank_score. After a failure, the input order and no score."""
        if not hits or self._failed:
            return hits
        try:
            logits = self._predict([(question, hit.embed_text) for hit in hits])
            if len(logits) != len(hits) or not all(map(math.isfinite, logits)):
                raise ValueError("the reranker returned unusable scores")
        except Exception:
            # Trying again on every request would only make every request slow.
            self._failed = True
            logger.warning("the reranker failed, so search order is used until a restart", exc_info=True)
            return hits
        scored = [replace(hit, rerank_score=1 / (1 + math.exp(-max(-60.0, value)))) for hit, value in zip(hits, logits)]
        return sorted(scored, key=lambda hit: -hit.rerank_score)


def build_reranker(settings) -> CrossEncoderReranker | None:
    if not settings.reranker_enabled:
        return None
    return CrossEncoderReranker(settings.reranker_model, settings.reranker_revision)

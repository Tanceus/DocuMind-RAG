import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from app.models.tables import Chunk

CANDIDATES = 50  # Read from each ranking before they are combined.
RRF_K = 60  # The usual value for reciprocal rank fusion.
MAX_KEYWORDS = 64


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    filename: str
    chunk_index: int
    content: str
    score: float  # Cosine similarity, whichever method found the chunk.
    title: str | None = None
    heading_path: str | None = None
    section_url: str | None = None
    rerank_score: float | None = None  # 0 to 1. None if the reranker did not run.

    @property
    def embed_text(self) -> str:
        return f"{self.heading_path}\n\n{self.content}" if self.heading_path else self.content


def cosine_similarity(left: list[float], right: list[float]) -> float:
    left = coerce_embedding(left)
    right = coerce_embedding(right)
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def coerce_embedding(value) -> list[float]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.strip().strip("[]")
        if not raw:
            return []
        return [float(part) for part in raw.split(",") if part.strip()]
    return [float(item) for item in value]


def rank_chunks(items, query_embedding: list[float], k: int):
    scored = []
    for item in items:
        score = cosine_similarity(query_embedding, item.embedding)
        scored.append((score, item))
    scored.sort(key=lambda pair: (-pair[0], pair[1].chunk_index))
    return scored[:k]


def pg_search_statement(user_id: str, embedding: list[float], k: int):
    distance = Chunk.embedding.cosine_distance(embedding)
    return (
        select(Chunk, distance.label("distance"))
        .where(Chunk.user_id == user_id)
        .order_by(distance)
        .limit(k)
    )


def search(db: Session, user_id: str, embedding: list[float], k: int) -> list[RetrievedChunk]:
    k = max(1, min(k, 20))
    return _vector_ranking(db, user_id, embedding, k)


def retrieve(db: Session, user_id: str, query: str, embedding: list[float], k: int, mode: str) -> list[RetrievedChunk]:
    """The best k chunks of one user, best first."""
    k = max(1, min(k, CANDIDATES))
    if mode == "vector":
        return _vector_ranking(db, user_id, embedding, k)
    if mode == "keyword":
        return _keyword_ranking(db, user_id, query, embedding, k)
    if mode == "hybrid":
        rankings = [
            _vector_ranking(db, user_id, embedding, CANDIDATES),
            _keyword_ranking(db, user_id, query, embedding, CANDIDATES),
        ]
        return reciprocal_rank_fusion(rankings)[:k]
    raise ValueError(f"unknown retrieval mode: {mode!r}")


def find_chunks(db: Session, user_id: str, query: str, k: int, embedder, settings, reranker=None) -> list[RetrievedChunk]:
    """The whole search: embed, retrieve and, if it is on, rerank."""
    vector = embedder.embed([query])[0]
    if reranker is None:
        return retrieve(db, user_id, query, vector, k, settings.retrieval_mode)
    hits = retrieve(db, user_id, query, vector, max(k, settings.rerank_candidates), settings.retrieval_mode)
    return reranker.rerank(query, hits)[:k]


def reciprocal_rank_fusion(rankings: list[list[RetrievedChunk]]) -> list[RetrievedChunk]:
    """Combine rankings by position only, because their scores are not comparable."""
    points: Counter[str] = Counter()
    hits = {}
    for ranking in rankings:
        for place, hit in enumerate(ranking, 1):
            points[hit.chunk_id] += 1 / (RRF_K + place)
            hits.setdefault(hit.chunk_id, hit)
    return sorted(hits.values(), key=lambda hit: (-points[hit.chunk_id], -hit.score, hit.chunk_id))


def keywords(query: str) -> list[str]:
    """Letters and digits only, so the words are safe to place in a tsquery."""
    return list(dict.fromkeys(re.findall(r"[^\W_]+", query.lower())))[:MAX_KEYWORDS]


def pg_keyword_statement(user_id: str, words: list[str], embedding: list[float], k: int):
    # Any word may match: a support question is too long for every word to be in one chunk.
    tsquery = func.to_tsquery("english", " | ".join(words))
    vector = literal_column("chunks.search_vector")
    rank = func.ts_rank(vector, tsquery, 1)  # 1: long chunks do not win by length alone.
    return (
        select(Chunk, Chunk.embedding.cosine_distance(embedding).label("distance"))
        .where(Chunk.user_id == user_id, vector.op("@@")(tsquery))
        .order_by(rank.desc(), Chunk.id)
        .limit(k)
    )


def _is_postgres(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def _vector_ranking(db: Session, user_id: str, embedding: list[float], k: int) -> list[RetrievedChunk]:
    if _is_postgres(db):
        return _search_postgres(db, user_id, embedding, k)
    return _search_python(db, user_id, embedding, k)


def _keyword_ranking(db: Session, user_id: str, query: str, embedding: list[float], k: int) -> list[RetrievedChunk]:
    words = keywords(query)
    if not words:
        return []
    if _is_postgres(db):
        rows = db.execute(pg_keyword_statement(user_id, words, embedding, k)).all()
        return [_to_hit(chunk, 1.0 - float(distance)) for chunk, distance in rows]
    # SQLite is only for tests: count the shared words.
    ranked = []
    for chunk in db.scalars(select(Chunk).where(Chunk.user_id == user_id)):
        shared = set(words) & set(keywords(f"{chunk.heading_path or ''} {chunk.content}"))
        if shared:
            ranked.append((-len(shared), chunk.id, chunk))
    return [_to_hit(chunk, cosine_similarity(embedding, chunk.embedding)) for *_, chunk in sorted(ranked)[:k]]


def _search_python(db: Session, user_id: str, embedding: list[float], k: int) -> list[RetrievedChunk]:
    rows = db.scalars(select(Chunk).where(Chunk.user_id == user_id)).all()
    ranked = rank_chunks(rows, embedding, k)
    return [_to_hit(chunk, score) for score, chunk in ranked]


def _search_postgres(db: Session, user_id: str, embedding: list[float], k: int) -> list[RetrievedChunk]:
    rows = db.execute(pg_search_statement(user_id, embedding, k)).all()
    hits = []
    for chunk, distance in rows:
        score = 1.0 - float(distance)
        hits.append(_to_hit(chunk, score))
    return hits


def _to_hit(chunk: Chunk, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        document_id=chunk.document_id,
        filename=chunk.filename,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        score=score,
        title=chunk.title,
        heading_path=chunk.heading_path,
        section_url=chunk.section_url,
    )

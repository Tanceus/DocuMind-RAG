from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.tables import Chunk


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    filename: str
    chunk_index: int
    content: str
    score: float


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
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        return _search_postgres(db, user_id, embedding, k)
    return _search_python(db, user_id, embedding, k)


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
    )

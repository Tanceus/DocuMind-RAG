"""Retrieval-augmented answering.

Pipeline: question -> embedding -> top-k chunks -> prompt -> language model.
The system prompt is a constant. Document text is placed only in the user message.
"""

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.tables import Conversation, Document, Message
from app.services.retrieval_service import find_chunks
from app.utils.errors import DocuMindError

EXCERPT_CHARS = 240
HISTORY_LIMIT = 6


def rag_cache_key(user_id: str, fingerprint: str, question: str) -> str:
    digest = hashlib.sha256(question.strip().lower().encode()).hexdigest()
    return f"documind:rag:{user_id}:{fingerprint}:{digest}"


def document_fingerprint(db: Session, user_id: str) -> str:
    rows = db.execute(
        select(Document.id, Document.created_at).where(Document.user_id == user_id)
    ).all()
    raw = "|".join(sorted(f"{row.id}:{row.created_at}" for row in rows))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# Anything here can change an answer to the same question over the same documents.
ANSWER_SETTINGS = (
    "embedding_backend", "embedding_model", "top_k", "retrieval_mode",
    "reranker_enabled", "reranker_model", "reranker_revision", "rerank_candidates",
    "llm_provider", "llm_model",
)


def settings_fingerprint(settings) -> str:
    """Changes the cache key, so a new setting never returns an answer made with the old one."""
    raw = "|".join(f"{name}={getattr(settings, name)}" for name in ANSWER_SETTINGS)
    return hashlib.sha256(raw.encode()).hexdigest()[:8]


class RagService:
    def __init__(self, embedder, llm, cache, settings, reranker=None):
        self.embedder = embedder
        self.llm = llm
        self.cache = cache
        self.settings = settings
        self.reranker = reranker

    def search(self, db: Session, user_id: str, query: str, top_k: int):
        self._validate_question(query)
        hits = find_chunks(db, user_id, query, min(top_k, 20), self.embedder, self.settings, self.reranker)
        return [_public_source(hit) for hit in hits]

    def answer(self, db: Session, user_id: str, question: str, conversation_id: str | None):
        self._validate_question(question)
        conversation = _owned_conversation(db, user_id, conversation_id) if conversation_id else None
        history = _recent_history(db, conversation.id) if conversation else []
        fingerprint = document_fingerprint(db, user_id)
        key = rag_cache_key(user_id, f"{fingerprint}:{settings_fingerprint(self.settings)}", question)
        cached = None if history else self.cache.get_json(key)

        if cached:
            answer_text = cached["answer"]
            sources = cached["sources"]
            hit_count = cached["hit_count"]
            from_cache = True
        else:
            hits = find_chunks(
                db, user_id, question, self.settings.top_k, self.embedder, self.settings, self.reranker
            )
            answer_text = self.llm.generate(question=question, hits=hits, history=history)
            sources = [_public_source(hit) for hit in hits]
            hit_count = len(hits)
            from_cache = False
            if not history:
                self.cache.set_json(
                    key,
                    {"answer": answer_text, "sources": sources, "hit_count": hit_count},
                    self.settings.cache_ttl_seconds,
                )

        # Saved in the same commit as its messages, so a failed answer leaves nothing behind.
        if conversation is None:
            conversation = Conversation(user_id=user_id, title=question.strip()[:80])
            db.add(conversation)
            db.flush()
        now = datetime.now(timezone.utc)
        db.add(
            Message(
                conversation_id=conversation.id,
                role="user",
                content=question,
                created_at=now,
            )
        )
        db.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=answer_text,
                sources=sources,
                created_at=now + timedelta(microseconds=1),
            )
        )
        db.commit()
        return {
            "conversation_id": conversation.id,
            "answer": answer_text,
            "sources": sources,
            "retrieval": {
                "top_k": self.settings.top_k,
                "hit_count": hit_count,
                "cached": from_cache,
            },
        }

    def _validate_question(self, question: str) -> None:
        if "\x00" in question:
            raise DocuMindError("question contains invalid characters")
        if len(question) > self.settings.max_query_chars:
            raise DocuMindError("question is too long")


def _public_source(hit) -> dict:
    excerpt = hit.content.strip()
    if len(excerpt) > EXCERPT_CHARS:
        excerpt = excerpt[:EXCERPT_CHARS].rsplit(" ", 1)[0] + "..."
    return {
        "document_id": hit.document_id,
        "filename": hit.filename,
        "chunk_index": hit.chunk_index,
        "score": round(hit.score, 4),
        "excerpt": excerpt,
    }


def _owned_conversation(db: Session, user_id: str, conversation_id: str) -> Conversation:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user_id:
        raise DocuMindError("conversation not found", status_code=404)
    return conversation


def _recent_history(db: Session, conversation_id: str) -> list[dict]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(HISTORY_LIMIT)
    ).all()
    ordered = list(reversed(rows))
    return [{"role": row.role, "content": row.content} for row in ordered]


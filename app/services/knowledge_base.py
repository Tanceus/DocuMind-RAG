"""Shared documents owned by a reserved account that nobody can log in to.

Only the admin script writes here, so the upload quotas for real users stay as
they are. User searches still filter by the user's own id and never see these chunks.
"""

import uuid

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.tables import Chunk, Document, User
from app.utils.chunking import chunk_text

KNOWLEDGE_BASE_USER_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "documind:knowledge-base"))
# Registration needs a dot in the domain, so nobody can claim this address first.
_EMAIL = "knowledge-base@shared"
# Not in "salt$digest" form, so no password matches it.
_NO_PASSWORD = "disabled"


def replace_knowledge_base(db: Session, embedder, pages: dict[str, str]) -> tuple[int, int]:
    """Swap in these pages in one transaction. Return (pages, chunks)."""
    settings = get_settings()
    prepared = []
    for name, text in pages.items():
        chunks = chunk_text(text, settings.chunk_size, settings.chunk_overlap)
        if chunks:
            prepared.append((name, len(text.encode()), chunks, embedder.embed(chunks)))
    if not prepared:
        raise ValueError("there are no pages to load")

    try:
        if db.get(User, KNOWLEDGE_BASE_USER_ID) is None:
            db.add(User(id=KNOWLEDGE_BASE_USER_ID, email=_EMAIL, password_hash=_NO_PASSWORD))
            db.flush()
        remove_knowledge_base(db, commit=False)
        for name, size, chunks, vectors in prepared:
            document = Document(
                user_id=KNOWLEDGE_BASE_USER_ID, filename=name, byte_size=size, chunk_count=len(chunks)
            )
            db.add(document)
            db.flush()
            db.add_all(
                Chunk(
                    document_id=document.id,
                    user_id=KNOWLEDGE_BASE_USER_ID,
                    filename=name,
                    chunk_index=index,
                    content=content,
                    embedding=vector,
                )
                for index, (content, vector) in enumerate(zip(chunks, vectors, strict=True))
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return len(prepared), sum(len(chunks) for _, _, chunks, _ in prepared)


def remove_knowledge_base(db: Session, commit: bool = True) -> None:
    db.execute(delete(Chunk).where(Chunk.user_id == KNOWLEDGE_BASE_USER_ID))
    db.execute(delete(Document).where(Document.user_id == KNOWLEDGE_BASE_USER_ID))
    if commit:
        db.commit()

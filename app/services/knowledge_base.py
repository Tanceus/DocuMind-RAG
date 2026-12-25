"""Shared documents owned by a reserved account that nobody can log in to.

Only the admin script writes here, so the upload quotas for real users stay as
they are. User searches still filter by the user's own id and never see these chunks.
"""

import uuid
from collections.abc import Callable

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.tables import Chunk, Document, User
from app.utils.chunking import chunk_text
from app.utils.markdown import Passage, split_markdown

KNOWLEDGE_BASE_USER_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "documind:knowledge-base"))
# Registration needs a dot in the domain, so nobody can claim this address first.
_EMAIL = "knowledge-base@shared"
# Not in "salt$digest" form, so no password matches it.
_NO_PASSWORD = "disabled"


def replace_knowledge_base(
    db: Session, embedder, pages: dict[str, str], section_link: Callable[[str, str], str] | None = None
) -> tuple[int, int]:
    """Swap in these Markdown pages in one transaction. Return (pages, chunks).

    section_link(page, anchor) gives the public address of a section.
    """
    settings = get_settings()
    prepared = []
    for name, text in pages.items():
        if settings.markdown_chunking:
            passages = split_markdown(text, embedder.count_tokens, embedder.max_tokens)
        else:
            passages = [Passage(chunk) for chunk in chunk_text(text, settings.chunk_size, settings.chunk_overlap)]
        if passages:
            prepared.append((name, len(text.encode()), passages))
    if not prepared:
        raise ValueError("there are no pages to load")
    # One call for all pages: the model sorts them by length, which is much faster.
    vectors = iter(embedder.embed([passage.embed_text for _, _, passages in prepared for passage in passages]))

    try:
        if db.get(User, KNOWLEDGE_BASE_USER_ID) is None:
            db.add(User(id=KNOWLEDGE_BASE_USER_ID, email=_EMAIL, password_hash=_NO_PASSWORD))
            db.flush()
        remove_knowledge_base(db, commit=False)
        for name, size, passages in prepared:
            document = Document(
                user_id=KNOWLEDGE_BASE_USER_ID, filename=name, byte_size=size, chunk_count=len(passages)
            )
            db.add(document)
            db.flush()
            db.add_all(
                Chunk(
                    document_id=document.id,
                    user_id=KNOWLEDGE_BASE_USER_ID,
                    filename=name,
                    chunk_index=index,
                    title=passage.title,
                    heading_path=passage.heading_path,
                    section_url=section_link(name, passage.anchor) if section_link and passage.anchor else None,
                    content=passage.content,
                    embedding=next(vectors),
                )
                for index, passage in enumerate(passages)
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return len(prepared), sum(len(passages) for _, _, passages in prepared)


def remove_knowledge_base(db: Session, commit: bool = True) -> None:
    db.execute(delete(Chunk).where(Chunk.user_id == KNOWLEDGE_BASE_USER_ID))
    db.execute(delete(Document).where(Document.user_id == KNOWLEDGE_BASE_USER_ID))
    if commit:
        db.commit()

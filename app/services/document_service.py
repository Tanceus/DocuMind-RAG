import logging
import re
from pathlib import Path

from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.tables import Chunk, Document, User
from app.utils.chunking import chunk_text
from app.utils.errors import DocuMindError
from app.utils.markdown import Passage, split_markdown

logger = logging.getLogger("documind")

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
UNSUPPORTED_MESSAGE = "only PDF, TXT and Markdown files are supported"


def safe_filename(filename: str) -> str:
    base = Path(filename or "").name.strip()
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    if not base:
        raise DocuMindError("invalid filename")
    return base[:200]


def validate_upload(filename: str, data: bytes, max_bytes: int) -> str:
    if not data:
        raise DocuMindError("file is empty")
    if len(data) > max_bytes:
        raise DocuMindError("file exceeds the maximum upload size", status_code=413)
    safe_name = safe_filename(filename)
    extension = Path(safe_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS or not Path(safe_name).stem.strip("."):
        raise DocuMindError(UNSUPPORTED_MESSAGE)
    if extension in {".txt", ".md"} and b"\x00" in data:
        raise DocuMindError("text file contains binary data")
    return safe_name


def extract_text(filename: str, data: bytes) -> str:
    extension = Path(filename).suffix.lower()
    if extension in {".txt", ".md"}:
        text = _decode_text(data)
    elif extension == ".pdf":
        text = _extract_pdf(data)
    else:
        raise DocuMindError(UNSUPPORTED_MESSAGE)
    # PostgreSQL text columns cannot store NUL, and pypdf can return it.
    text = text.replace("\x00", " ")
    if not text.strip():
        raise DocuMindError("no text could be extracted from the document")
    return text


def ingest_document(db: Session, embedder, user_id: str, filename: str, data: bytes) -> Document:
    _check_document_limit(db, user_id)
    safe_name, passages = prepare_passages(embedder, filename, data)
    vectors = embedder.embed([passage.embed_text for passage in passages])
    if len(vectors) != len(passages):
        raise DocuMindError("embedding pipeline returned an unexpected result", status_code=500)
    # Locking the user row makes parallel uploads wait here, so they cannot pass together.
    db.execute(select(User.id).where(User.id == user_id).with_for_update())
    _check_document_limit(db, user_id)
    document = Document(user_id=user_id, filename=safe_name, byte_size=len(data), chunk_count=len(passages))
    db.add(document)
    db.flush()
    for index, (passage, vector) in enumerate(zip(passages, vectors)):
        db.add(
            Chunk(
                document_id=document.id,
                user_id=user_id,
                filename=safe_name,
                chunk_index=index,
                title=passage.title,
                heading_path=passage.heading_path,
                section_url=f"{safe_name}#{passage.anchor}" if passage.anchor else None,
                content=passage.content,
                embedding=vector,
            )
        )
    db.commit()
    db.refresh(document)
    return document


def _check_document_limit(db: Session, user_id: str) -> None:
    limit = get_settings().max_documents_per_user
    count = db.scalar(select(func.count()).select_from(Document).where(Document.user_id == user_id))
    if count >= limit:
        raise DocuMindError(f"document limit reached ({limit}). Delete a document first.", status_code=409)


def prepare_passages(embedder, filename: str, data: bytes) -> tuple[str, list[Passage]]:
    settings = get_settings()
    safe_name = validate_upload(filename, data, settings.max_upload_bytes)
    text = extract_text(safe_name, data)
    if safe_name.lower().endswith(".md") and settings.markdown_chunking:
        passages = split_markdown(text, embedder.count_tokens, embedder.max_tokens)
    else:
        passages = [Passage(chunk) for chunk in chunk_text(text, settings.chunk_size, settings.chunk_overlap)]
    if not passages:
        raise DocuMindError("no text could be extracted from the document")
    if len(passages) > settings.max_chunks_per_document:
        raise DocuMindError("document is too long to index")
    return safe_name, passages


def _decode_text(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _extract_pdf(data: bytes) -> str:
    from io import BytesIO

    try:
        reader = PdfReader(BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        # Damaged or encrypted files make pypdf raise many types, including KeyError
        # and AttributeError. The file is untrusted input, so all of them are a 400.
        logger.warning("could not read a PDF: %s", type(exc).__name__)
        raise DocuMindError("could not read the PDF") from exc
    return "\n\n".join(pages)

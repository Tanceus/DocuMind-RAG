from fastapi import APIRouter, Depends, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.tables import Document, User
from app.schemas.document import DocumentOut
from app.services.document_service import ingest_document
from app.services.rate_limit import limit_by_user_and_ip
from app.utils.errors import DocuMindError

router = APIRouter()


@router.post("", response_model=DocumentOut, status_code=201, dependencies=[limit_by_user_and_ip("upload")])
def upload_document(
    request: Request,
    file: UploadFile,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    data = file.file.read(settings.max_upload_bytes + 1)
    document = ingest_document(db, request.app.state.embedder, user.id, file.filename or "", data)
    return document


@router.get("", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Document).where(Document.user_id == user.id).order_by(Document.created_at.desc())
    ).all()
    return rows


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = _owned_document(db, user.id, document_id)
    return document


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    document = _owned_document(db, user.id, document_id)
    db.delete(document)
    db.commit()


def _owned_document(db: Session, user_id: str, document_id: str) -> Document:
    document = db.get(Document, document_id)
    if document is None or document.user_id != user_id:
        raise DocuMindError("document not found", status_code=404)
    return document

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.tables import Conversation, Message, User
from app.schemas.chat import ChatRequest, ChatResponse, ConversationOut, MessageOut, SearchRequest, SourceOut
from app.services.rate_limit import daily_chat_cap, limit_by_user_and_ip
from app.utils.errors import DocuMindError

router = APIRouter()


@router.post("/search", response_model=list[SourceOut], dependencies=[limit_by_user_and_ip("search")])
def search_documents(
    body: SearchRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return request.app.state.rag.search(db, user.id, body.query, body.top_k)


@router.post("/chat", response_model=ChatResponse, dependencies=[limit_by_user_and_ip("chat"), daily_chat_cap])
def chat(
    body: ChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return request.app.state.rag.answer(db, user.id, body.question, body.conversation_id)


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.created_at.desc())
    ).all()
    return [ConversationOut(id=row.id, title=row.title, created_at=row.created_at, messages=[]) for row in rows]


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def get_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        raise DocuMindError("conversation not found", status_code=404)
    messages = db.scalars(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at)
    ).all()
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        messages=[
            MessageOut(
                id=message.id,
                role=message.role,
                content=message.content,
                sources=message.sources,
                created_at=message.created_at,
            )
            for message in messages
        ],
    )

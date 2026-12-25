import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.config import get_settings, require_safe_jwt_secret
from app.database import SessionLocal, init_db_with_retry
from app.routers import auth, chat, documents, health, support
from app.services.cache_service import build_cache
from app.services.embedding_service import build_embedder
from app.services.llm_service import build_llm, build_support_model
from app.services.rag_service import RagService
from app.services.rate_limit import RateLimiter, parse_limit
from app.services.rerank_service import build_reranker
from app.services.support_service import SupportService
from app.utils.errors import DocuMindError

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    require_safe_jwt_secret(settings)
    embedder = build_embedder(settings)
    app.state.embedder = embedder
    reranker = build_reranker(settings)
    app.state.reranker = reranker
    app.state.cache = build_cache(settings)
    app.state.limiter = RateLimiter(app.state.cache)
    for scope in ("register", "login", "upload", "search", "chat", "support"):
        parse_limit(getattr(settings, f"rate_limit_{scope}"))  # Fail at startup, not on a request.
    app.state.rag = RagService(embedder, build_llm(settings), app.state.cache, settings, reranker)
    support_service = SupportService(embedder, reranker, settings, SessionLocal, build_support_model(settings))
    app.state.support = support_service
    if settings.init_db_on_startup:
        init_db_with_retry()
    if settings.embedding_backend == "sentence_transformers":
        embedder.warmup()
    if reranker:
        reranker.warmup()
    yield
    support_service.close()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
    app.add_exception_handler(DocuMindError, _handle_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.include_router(health.router, tags=["health"])
    app.include_router(auth.router, prefix="/auth", tags=["auth"])
    app.include_router(documents.router, prefix="/documents", tags=["documents"])
    app.include_router(chat.router, tags=["chat"])
    app.include_router(support.router, prefix="/support", tags=["support"])

    @app.get("/")
    def root():
        return {"name": settings.app_name, "docs": "/docs"}

    return app


def _handle_error(_request, exc: DocuMindError):
    retry_after = getattr(exc, "retry_after", None)
    headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message}, headers=headers)



def _handle_validation_error(_request, exc: RequestValidationError):
    # FastAPI's default body includes the submitted value, which can be a password.
    detail = [{"type": e["type"], "loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


app = create_app()

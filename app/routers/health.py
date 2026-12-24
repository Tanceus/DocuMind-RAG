from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db

router = APIRouter()


@router.get("/health")
def health(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    database_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        database_ok = False
    cache_ok = False
    cache = getattr(request.app.state, "cache", None)
    if cache is not None:
        cache_ok = cache.ping()
    ok = database_ok and cache_ok
    return JSONResponse(
        status_code=200 if ok else 503,
        content={
            "status": "ok" if ok else "degraded",
            "database": database_ok,
            "cache": cache_ok,
            "embedding_backend": settings.embedding_backend,
            "llm_provider": settings.llm_provider,
        },
    )

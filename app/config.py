from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PUBLIC_JWT_SECRET = "dev-only-change-me-32-characters"
MIN_JWT_SECRET_BYTES = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "DocuMind"
    app_env: str = "production"
    require_production: bool = False
    database_url: str = "postgresql+psycopg://documind:documind@localhost:5432/documind"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = PUBLIC_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24

    embedding_backend: str = "sentence_transformers"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384

    chunk_size: int = 500
    chunk_overlap: int = 80
    # Split Markdown by heading. False uses the plain text chunks above for it too.
    markdown_chunking: bool = True
    top_k: int = 4
    # "vector" compares meaning, "keyword" compares words, "hybrid" combines both rankings.
    retrieval_mode: Literal["vector", "keyword", "hybrid"] = "vector"
    # Reorder the best search results with a second, slower CPU model.
    reranker_enabled: bool = False
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L6-v2"
    reranker_revision: str = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    rerank_candidates: int = Field(default=20, ge=1, le=50)
    # A support question is handed over if its best passage scores less than this.
    # The first is for cosine similarity. The second is used when the reranker ran.
    support_min_similarity: float = 0.6
    support_min_rerank: float = 0.5
    support_timeout_seconds: float = Field(default=20, gt=0)
    support_max_parallel: int = Field(default=2, ge=1)
    # Lets the LLM below word the support answers. The question is then sent to it.
    support_llm_enabled: bool = False
    max_upload_bytes: int = 5 * 1024 * 1024
    max_query_chars: int = 2000
    max_chunks_per_document: int = 400
    max_documents_per_user: int = 20

    llm_provider: str = "extractive"
    llm_api_base: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_max_tokens: int = Field(default=500, ge=1)
    cache_ttl_seconds: int = 600

    # Requests per window, written as "count/seconds". Register and login count by
    # client address. The others count by user and, separately, by address.
    rate_limit_register: str = "5/3600"
    rate_limit_login: str = "10/60"
    rate_limit_upload: str = "10/3600"
    rate_limit_search: str = "30/60"
    rate_limit_chat: str = "15/60"
    rate_limit_support: str = "30/60"
    # Days are counted in UTC.
    daily_chats_per_user: int = 50
    daily_chats_total: int = 500
    daily_support_per_user: int = 500
    daily_support_total: int = 1000

    testing: bool = False
    init_db_on_startup: bool = True


def require_safe_jwt_secret(settings: Settings) -> None:
    """Stop startup when anyone who has read this repository could forge a token."""
    if settings.require_production and settings.app_env != "production":
        raise RuntimeError("this deployment needs APP_ENV=production")
    if settings.app_env == "development":
        return
    secret = settings.jwt_secret
    if secret == PUBLIC_JWT_SECRET or len(secret.encode()) < MIN_JWT_SECRET_BYTES:
        raise RuntimeError(
            f"JWT_SECRET must be a private value of at least {MIN_JWT_SECRET_BYTES} bytes. "
            "Set APP_ENV=development to allow the public default on a local machine."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

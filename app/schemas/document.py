from datetime import datetime

from pydantic import BaseModel


class DocumentOut(BaseModel):
    id: str
    filename: str
    byte_size: int
    chunk_count: int
    created_at: datetime

    model_config = {"from_attributes": True}

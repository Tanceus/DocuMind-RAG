from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SupportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000, examples=["How do I allow requests from my frontend origin?"])

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        question = value.replace("\x00", "").strip()
        if not question:
            raise ValueError("question is empty")
        return question


class CitationOut(BaseModel):
    title: str | None
    section: str | None
    url: str
    quote: str


class SupportResponse(BaseModel):
    decision: Literal["answer", "hand_over"]
    answer: str | None
    citations: list[CitationOut]
    reason: Literal[
        "supported",
        "nothing_found",
        "low_confidence",
        "no_section_link",
        "model_failed",
        "model_handed_over",
        "invalid_citation",
    ]

"""Answer a support question from the shared knowledge base, or hand over to a human.

An answer always quotes a stored passage and links its section. The link comes from
the database, never from the question or from a language model.
"""

from dataclasses import dataclass, field

from app.services.retrieval_service import RetrievedChunk

# Reasons, so a caller can act on them without reading a sentence.
SUPPORTED = "supported"
NOTHING_FOUND = "nothing_found"
LOW_CONFIDENCE = "low_confidence"
NO_SECTION_LINK = "no_section_link"


@dataclass(frozen=True)
class Citation:
    title: str | None
    section: str | None
    url: str
    quote: str


@dataclass(frozen=True)
class SupportAnswer:
    decision: str  # "answer" or "hand_over"
    reason: str
    answer: str | None = None
    citations: list[Citation] = field(default_factory=list)


def hand_over(reason: str) -> SupportAnswer:
    return SupportAnswer("hand_over", reason)


def confidence(hit: RetrievedChunk) -> float:
    return hit.score if hit.rerank_score is None else hit.rerank_score


def is_supported(hit: RetrievedChunk, settings) -> bool:
    """The two scores have different scales, so each has its own limit."""
    limit = settings.support_min_similarity if hit.rerank_score is None else settings.support_min_rerank
    return confidence(hit) >= limit


def cite(hit: RetrievedChunk) -> Citation:
    return Citation(hit.title, hit.heading_path, hit.section_url, hit.content)


def decide(hits: list[RetrievedChunk], settings) -> SupportAnswer:
    """Quote the best passage if it is close enough to the question and has a link."""
    if not hits:
        return hand_over(NOTHING_FOUND)
    best = hits[0]
    if not is_supported(best, settings):
        return hand_over(LOW_CONFIDENCE)
    if not (best.section_url or "").startswith("https://"):
        return hand_over(NO_SECTION_LINK)
    return SupportAnswer("answer", SUPPORTED, best.content, [cite(best)])

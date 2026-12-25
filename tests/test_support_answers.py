from dataclasses import replace

import pytest

from app.config import get_settings
from app.services.embedding_service import HashingEmbedder
from app.services.knowledge_base import replace_knowledge_base
from app.services.retrieval_service import RetrievedChunk
from app.services.support_service import decide
from eval.support import score, tradeoff

URL = "https://fastapi.tiangolo.com/tutorial/cors/#cors"
HIT = RetrievedChunk("c", "d", "cors.md", 0, "Use CORSMiddleware.", 0.9, "CORS", "CORS > Use it", URL)


@pytest.fixture()
def settings(monkeypatch):
    monkeypatch.setattr(get_settings(), "support_min_similarity", 0.6)
    monkeypatch.setattr(get_settings(), "support_min_rerank", 0.5)
    return get_settings()


def test_an_answer_quotes_and_links_its_section(settings):
    result = decide([HIT], settings)
    assert (result.decision, result.reason, result.answer) == ("answer", "supported", HIT.content)
    [citation] = result.citations
    assert (citation.url, citation.section, citation.quote) == (URL, "CORS > Use it", HIT.content)


@pytest.mark.parametrize(
    "hits, reason",
    [
        ([], "nothing_found"),
        ([replace(HIT, score=0.59)], "low_confidence"),
        ([replace(HIT, rerank_score=0.49)], "low_confidence"),
        ([replace(HIT, section_url=None)], "no_section_link"),
        ([replace(HIT, section_url="javascript:alert(1)")], "no_section_link"),
    ],
)
def test_no_supporting_section_means_hand_over(settings, hits, reason):
    result = decide(hits, settings)
    assert (result.decision, result.reason, result.answer, result.citations) == ("hand_over", reason, None, [])


def test_the_reranker_score_replaces_the_similarity(settings):
    assert decide([replace(HIT, score=0.1, rerank_score=0.8)], settings).decision == "answer"


def case(expected, rank, value):
    return {"expected": expected, "first_correct_rank": rank, "confidence": value}


def test_the_best_limit_respects_the_allowed_wrong_answers():
    hand_over = [case("hand_over", None, value) for value in (0.9, 0.5, 0.3, 0.2, 0.1)]
    cases = [case("answer", 1, 0.8), case("answer", 1, 0.6), case("answer", 1, 0.4), case("answer", 2, 0.7), *hand_over]
    # 0.4 would also answer the 0.5 hand-over question: 2 of 5 is more than 20%.
    assert tradeoff.best_limit(cases) == {"limit": 0.6, "correct": 2, "wrong_section": 1, "should_hand_over": 1}
    assert tradeoff.best_limit([case("answer", 1, 0.1), *hand_over]) is None


def test_the_scorer_can_use_the_support_decision(db, settings):
    page, text = "tutorial/cors.md", "# CORS { #cors }\n\nUse CORSMiddleware to allow a frontend origin."
    embedder = HashingEmbedder(384)
    replace_knowledge_base(db, embedder, {page: text}, lambda name, anchor: f"https://docs.example/{name}#{anchor}")
    chunk_map = score.load_chunk_map(db, {page: text})
    question = {"id": "x", "expected": "answer", "sections": [f"{page}#cors"]}
    good = score.score_question(db, question, "CORS\n\n" + text.split("\n\n")[1], embedder, None, settings, chunk_map)
    assert (good["outcome"], good["confidence"]) == ("answered_correctly", 1.0)
    bad = score.score_question(db, question, "bananas and pears", embedder, None, settings, chunk_map)
    assert bad["outcome"] == "wrongly_handed_over"

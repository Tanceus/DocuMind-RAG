"""No network, key, downloaded docs or raw posts: only the committed labels and made-up pages."""

import json
import re

import pytest

from app.config import get_settings
from app.services.embedding_service import HashingEmbedder
from app.services.knowledge_base import replace_knowledge_base
from app.services.llm_service import ExtractiveLLM
from app.utils.chunking import chunk_text, normalize_text
from eval.support import review, score
from eval.support.questions import QUESTIONS_PATH, load_questions

PAGE = "tutorial/cors.md"
TEXT = normalize_text(
    "# CORS { #cors }\n\nAn origin is the protocol, domain and port.\n\n"
    "## Use the middleware { #middleware }\n\n"
    + "Add CORSMiddleware to allow the frontend origin. " * 14
    + "\n\n## Wildcards { #wildcards }\n\nUse a star to allow all."
)


def question(number=1, **changes):
    item = {
        "id": f"discussion-{number}",
        "split": "dev",
        "expected": "answer",
        "sections": [f"{PAGE}#middleware"],
        "reference": "Add the middleware.",
        "status": "accepted",
    }
    return {**item, **changes}


def test_committed_questions_are_well_formed():
    questions = load_questions()
    assert len({q["id"] for q in questions}) == len(questions)
    dates = [q["created_at"] for q in questions]
    assert dates == sorted(dates)
    splits = [q["split"] for q in questions]
    assert splits == ["dev"] * splits.count("dev") + ["unseen"] * 60
    for q in questions:
        assert re.fullmatch(r"https://github\.com/fastapi/fastapi/(discussions|issues)/\d+", q["url"])
        assert (q["expected"] == "answer") == bool(q["sections"])
        assert q["status"] in ("unreviewed", "accepted", "fixed", "rejected")
        assert q["summary"] and q["reference"]


def test_committed_questions_hold_no_raw_text_or_usernames():
    allowed = {
        "id", "url", "created_at", "split", "expected", "sections", "summary", "reference", "text_hash", "status",
    }
    for q in load_questions():
        assert set(q) == allowed
        assert len(q["summary"]) <= 120
        assert not re.search(r"(?<!\S)@(?!app\b)\w", q["summary"] + " " + q["reference"])


def test_chunks_are_mapped_to_the_sections_they_cover():
    chunks = chunk_text(TEXT)
    mapped = score.chunk_sections(PAGE, TEXT, chunks)
    assert f"{PAGE}#cors" in mapped[0]
    assert any(f"{PAGE}#middleware" in sections for sections in mapped)
    assert f"{PAGE}#wildcards" in mapped[-1]
    assert f"{PAGE}#wildcards" not in mapped[0]


def test_repeated_text_is_mapped_in_page_order():
    text = "# A { #a }\n\nSame words here.\n\n# B { #b }\n\nSame words here."
    mapped = score.chunk_sections("p.md", text, ["Same words here.", "Same words here."])
    assert mapped == [{"p.md#a"}, {"p.md#b"}]


def test_a_chunk_from_another_version_is_an_error():
    with pytest.raises(ValueError, match="Load the knowledge base again"):
        score.chunk_sections(PAGE, TEXT, ["Not in this page."])


@pytest.mark.parametrize(
    "expected, answered, correct, result",
    [
        ("answer", True, True, "answered_correctly"),
        ("answer", True, False, "wrongly_answered"),
        ("answer", False, True, "wrongly_handed_over"),
        ("hand_over", True, False, "wrongly_answered"),
        ("hand_over", False, False, "correctly_handed_over"),
    ],
)
def test_outcomes(expected, answered, correct, result):
    assert score.outcome(expected, answered, correct) == result


def test_a_question_is_scored_against_the_shared_pages(db):
    # Works for both chunkers: sections are found from the text, not from stored headings.
    embedder = HashingEmbedder(384)
    replace_knowledge_base(db, embedder, {PAGE: TEXT})
    chunk_map = score.load_chunk_map(db, {PAGE: TEXT})
    text = "CORSMiddleware allow frontend origin"
    case = score.score_question(db, question(), text, embedder, ExtractiveLLM(), get_settings(), chunk_map)
    assert (case["first_correct_rank"], case["outcome"]) == (1, "answered_correctly")
    elsewhere = question(sections=["tutorial/testing.md#testing"])
    case = score.score_question(db, elsewhere, text, embedder, ExtractiveLLM(), get_settings(), chunk_map)
    assert (case["first_correct_rank"], case["outcome"]) == (None, "wrongly_answered")
    with pytest.raises(SystemExit, match="does not match"):
        score.load_chunk_map(db, {PAGE: TEXT, "other.md": "Other"})


def test_summary_counts_and_intervals():
    def case(expected, rank, result, ms):
        return {"expected": expected, "first_correct_rank": rank, "outcome": result, "ms": ms}

    summary = score.summarize(
        [
            case("answer", 1, "answered_correctly", 10),
            case("answer", 3, "wrongly_answered", 20),
            case("answer", None, "wrongly_handed_over", 30),
            case("hand_over", None, "wrongly_answered", 40),
        ]
    )
    assert [summary[f"section_in_top_{k}"]["count"] for k in (1, 4, 10)] == [1, 2, 2]
    assert (summary["answered_correctly"]["count"], summary["answered_correctly"]["of"]) == (1, 3)
    assert (summary["wrongly_answered"]["count"], summary["wrongly_answered"]["of"]) == (2, 4)
    assert summary["wrongly_answered_should_hand_over"]["rate"] == 1
    assert (summary["median_ms"]["value"], summary["p95_ms"]["value"]) == (25, 40)
    low, high = summary["section_in_top_4"]["ci95"]
    assert 0 <= low < 2 / 3 < high <= 1


def test_only_reviewed_questions_are_scored():
    questions = [question(1), question(2, status="unreviewed"), question(3, status="rejected"), question(4, status="fixed")]
    assert [q["id"] for q in score.select_questions(questions, "dev", False)] == ["discussion-1", "discussion-4"]
    with pytest.raises(SystemExit, match="No reviewed"):
        score.select_questions(questions[1:3], "dev", False)


def test_provisional_scoring_never_opens_the_unseen_set():
    questions = [question(1, status="unreviewed"), question(2, status="rejected"), question(3, split="unseen")]
    assert [q["id"] for q in score.select_questions(questions, "dev", False, provisional=True)] == ["discussion-1"]
    for split, final in [("unseen", False), ("unseen", True), ("dev", True)]:
        with pytest.raises(SystemExit, match="only for the development set"):
            score.select_questions(questions, split, final, provisional=True)
    assert "data" in score.PROVISIONAL_DIR.parts


def test_the_unseen_set_needs_the_final_flag_and_an_unchanged_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "LOCK_PATH", tmp_path / "unseen.lock")
    questions = [question(1), question(2, split="unseen", status="unreviewed")]
    with pytest.raises(SystemExit, match="Stage 7"):
        score.select_questions(questions, "unseen", False)
    with pytest.raises(SystemExit, match="not locked"):
        score.select_questions(questions, "unseen", True)
    with pytest.raises(SystemExit, match="still unreviewed"):
        review.lock(questions)
    questions[1]["status"] = "accepted"
    review.lock(questions)
    assert len(score.select_questions(questions, "unseen", True)) == 1
    questions[1]["expected"] = "hand_over"
    with pytest.raises(SystemExit, match="changed after"):
        score.select_questions(questions, "unseen", True)
    with pytest.raises(SystemExit, match="already locked"):
        review.lock(questions)


def test_a_fix_is_checked_before_it_is_saved():
    item = question(status="unreviewed")
    known = {f"{PAGE}#middleware", f"{PAGE}#wildcards"}
    for expected, sections, reference in [
        ("maybe", [], "x"),
        ("answer", ["tutorial/cors.md#nope"], "x"),
        ("answer", [], "x"),
        ("answer", [f"{PAGE}#wildcards"], ""),
    ]:
        with pytest.raises(ValueError):
            review.apply_fix(item, expected, sections, reference, known)
    assert item == question(status="unreviewed")
    review.apply_fix(item, "hand_over", [f"{PAGE}#wildcards"], "Not in the docs.", known)
    assert (item["expected"], item["sections"], item["status"]) == ("hand_over", [], "fixed")


def test_review_saves_each_answer(tmp_path, monkeypatch, capsys):
    raw = {"title": "CORS fails", "body": "The browser blocks it.", "replies": ["Use the middleware."]}
    items = [question(n, status="unreviewed", url="u", created_at="2024-01-01T00:00:00Z", text_hash=review.text_hash(raw)) for n in (1, 2, 3)]
    path = tmp_path / "questions.json"
    monkeypatch.setattr(review, "QUESTIONS_PATH", path)
    monkeypatch.setattr(review, "load_raw", lambda: {item["id"]: raw for item in items})
    monkeypatch.setattr(review, "load_pages", lambda: {PAGE: TEXT})
    answers = iter(["a", "f", "hand_over", "Not covered.", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    review.review(items, "dev")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [item["status"] for item in saved] == ["accepted", "fixed", "unreviewed"]
    assert saved[1]["expected"] == "hand_over"
    assert "tutorial/cors/#middleware" in capsys.readouterr().out


def test_committed_file_is_the_one_the_review_script_writes():
    text = QUESTIONS_PATH.read_text(encoding="utf-8")
    assert text == json.dumps(json.loads(text), indent=2, ensure_ascii=False) + "\n"

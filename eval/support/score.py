"""Score search and answers on the reviewed FastAPI support questions.

    python -m eval.support.score --name baseline

Needs the loaded knowledge base and the raw posts in data/. It calls the same
search and answer code as the API, without HTTP, so the chat limits do not apply.
The unseen set stays closed unless --final is given and the lock matches.
--provisional also scores unreviewed development labels, and saves outside Git.

Section hit: a retrieved chunk shares at least 100 characters with a correct section
(or all of the chunk or section, if that is shorter).
Answered correctly: the answer was given and the quoted chunk is a section hit. This
checks where the quote comes from, not whether it is a good reply to the question.
"""

import argparse
import hashlib
import json
import random
import statistics
import time
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path

from sqlalchemy import select

from app.config import get_settings
from app.models.tables import Chunk
from app.services.knowledge_base import KNOWLEDGE_BASE_USER_ID
from app.services.llm_service import ABSTAIN_MESSAGE, ExtractiveLLM
from app.services.retrieval_service import find_chunks
from app.services.rerank_service import build_reranker
from app.services.support_service import confidence, decide
from eval.support.corpus import DATA, SOURCE, load_pages, page_sections
from eval.support.questions import load_questions, load_raw, question_text, text_hash
from eval.support.review import check_lock

RESULTS_DIR = Path(__file__).with_name("results")
PROVISIONAL_DIR = DATA / "provisional"  # Ignored by Git.
PROVISIONAL_LABEL = "PROVISIONAL - labels not reviewed"
REVIEWED = ("accepted", "fixed")
DEPTH = 10
MIN_OVERLAP = 100


def squeeze(text: str) -> tuple[str, list[int]]:
    """Text without whitespace, and the original position of each character kept."""
    positions = [index for index, char in enumerate(text) if not char.isspace()]
    return "".join(text[index] for index in positions), positions


def chunk_sections(page: str, text: str, chunks: list[str]) -> list[set[str]]:
    """The sections that each chunk of a page covers. Chunks must be in page order."""
    squeezed, positions = squeeze(text)
    sections = [
        (section.id, bisect_left(positions, section.start), bisect_left(positions, section.end))
        for section in page_sections(page, text)
    ]
    covered = []
    cursor = 0
    for chunk in chunks:
        needle = squeeze(chunk)[0]
        start = squeezed.find(needle, cursor)
        if start < 0:
            raise ValueError(f"a stored chunk of {page} is not in the pinned page. Load the knowledge base again.")
        end = start + len(needle)
        covered.append(
            {
                section_id
                for section_id, first, last in sections
                if last > first and min(end, last) - max(start, first) >= min(MIN_OVERLAP, last - first, len(needle))
            }
        )
        cursor = start + 1
    return covered


def load_chunk_map(db, pages: dict[str, str]) -> dict[tuple[str, int], set[str]]:
    rows = db.execute(
        select(Chunk.filename, Chunk.chunk_index, Chunk.content)
        .where(Chunk.user_id == KNOWLEDGE_BASE_USER_ID)
        .order_by(Chunk.filename, Chunk.chunk_index)
    ).all()
    by_page = defaultdict(list)
    for filename, index, content in rows:
        by_page[filename].append((index, content))
    if set(by_page) != set(pages):
        raise SystemExit("The knowledge base does not match the pinned docs. Run: python -m scripts.load_knowledge_base")
    return {
        (page, index): sections
        for page, items in by_page.items()
        for (index, _), sections in zip(items, chunk_sections(page, pages[page], [content for _, content in items]))
    }


def select_questions(questions: list[dict], split: str, final: bool, provisional: bool = False) -> list[dict]:
    if provisional and (split != "dev" or final):
        raise SystemExit("Provisional scoring is only for the development set.")
    if provisional:
        return [q for q in questions if q["split"] == "dev" and q["status"] != "rejected"]
    if split == "unseen":
        if not final:
            raise SystemExit("The unseen set is only for the final run in Stage 7.")
        check_lock(questions)
    chosen = [q for q in questions if q["split"] == split and q["status"] in REVIEWED]
    if not chosen:
        raise SystemExit(f"No reviewed {split} questions. Run: python -m eval.support.review")
    return chosen


def outcome(expected: str, answered: bool, quote_is_correct: bool) -> str:
    if expected == "hand_over":
        return "wrongly_answered" if answered else "correctly_handed_over"
    if not answered:
        return "wrongly_handed_over"
    return "answered_correctly" if quote_is_correct else "wrongly_answered"


def score_question(db, question: dict, text: str, embedder, llm, settings, chunk_map: dict, reranker=None) -> dict:
    """With llm=None, the support service decides instead of the chat answerer."""
    started = time.perf_counter()
    hits = find_chunks(db, KNOWLEDGE_BASE_USER_ID, text, DEPTH, embedder, settings, reranker)
    if llm is None:
        answered = decide(hits, settings).decision == "answer"
    else:
        answered = ABSTAIN_MESSAGE not in llm.generate(text, hits[: settings.top_k], history=[])
    elapsed = (time.perf_counter() - started) * 1000
    correct = set(question["sections"])
    rank = next(
        (place for place, hit in enumerate(hits, 1) if chunk_map[hit.filename, hit.chunk_index] & correct), None
    )
    return {
        "id": question["id"],
        "expected": question["expected"],
        "first_correct_rank": rank,
        "outcome": outcome(question["expected"], answered, rank == 1),
        "confidence": round(confidence(hits[0]), 4) if hits else None,
        "top_score": round(hits[0].score, 4) if hits else None,
        "ms": round(elapsed, 1),
    }


def interval(values: list[float], statistic, rounds: int = 5000) -> list[float]:
    """95% percentile bootstrap interval, resampling questions."""
    rng = random.Random(20261225)
    results = sorted(statistic(rng.choices(values, k=len(values))) for _ in range(rounds))
    return [round(results[int(rounds * 0.025)], 4), round(results[int(rounds * 0.975) - 1], 4)]


def percentile_95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * 95 // 100) - 1)]


def summarize(cases: list[dict]) -> dict:
    answerable = [case for case in cases if case["expected"] == "answer"]
    hand_over = [case for case in cases if case["expected"] == "hand_over"]

    def share(group: list[dict], test) -> dict | None:
        if not group:
            return None
        values = [int(test(case)) for case in group]
        return {
            "count": sum(values),
            "of": len(values),
            "rate": round(statistics.fmean(values), 4),
            "ci95": interval(values, statistics.fmean),
        }

    def section_in_top(k: int) -> dict | None:
        return share(answerable, lambda case: case["first_correct_rank"] is not None and case["first_correct_rank"] <= k)

    def has(name: str):
        return lambda case: case["outcome"] == name

    times = [case["ms"] for case in cases]
    return {
        "section_in_top_1": section_in_top(1),
        "section_in_top_4": section_in_top(4),
        "section_in_top_10": section_in_top(10),
        "answered_correctly": share(answerable, has("answered_correctly")),
        "wrongly_handed_over": share(answerable, has("wrongly_handed_over")),
        "wrongly_answered": share(cases, has("wrongly_answered")),
        "wrongly_answered_answerable": share(answerable, has("wrongly_answered")),
        "wrongly_answered_should_hand_over": share(hand_over, has("wrongly_answered")),
        "median_ms": {"value": round(statistics.median(times), 1), "ci95": interval(times, statistics.median)},
        "p95_ms": {"value": round(percentile_95(times), 1), "ci95": interval(times, percentile_95)},
    }


def print_summary(summary: dict) -> None:
    for name, result in summary.items():
        if result is None:
            print(f"{name:36} no questions")
        elif "count" in result:
            low, high = result["ci95"]
            print(f"{name:36} {result['count']:3}/{result['of']:<3}  {result['rate']:6.1%}  (95% {low:.1%} to {high:.1%})")
        else:
            low, high = result["ci95"]
            print(f"{name:36} {result['value']:.0f} ms  (95% {low:.0f} to {high:.0f})")


def main() -> None:
    from app.database import SessionLocal
    from app.services.embedding_service import build_embedder

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", required=True, help="saved as eval/support/results/NAME.json")
    parser.add_argument("--split", choices=("dev", "unseen"), default="dev")
    parser.add_argument("--final", action="store_true", help="open the unseen set, once, in Stage 7")
    parser.add_argument("--provisional", action="store_true", help="development only: include unreviewed labels")
    parser.add_argument("--answerer", choices=("chat", "support"), default="chat", help="chat: the first version")
    args = parser.parse_args()

    directory = PROVISIONAL_DIR if args.provisional else RESULTS_DIR
    target = directory / f"{args.name}.json"
    if target.exists():
        raise SystemExit(f"{target.name} already exists. Choose another name.")
    questions = load_questions()
    chosen = select_questions(questions, args.split, args.final, args.provisional)
    raw = load_raw()
    changed = [q["id"] for q in chosen if q["id"] not in raw or text_hash(raw[q["id"]]) != q["text_hash"]]
    if changed:
        raise SystemExit(f"The local posts differ from the labelled ones: {', '.join(changed)}")

    settings = get_settings()
    embedder = build_embedder(settings)
    reranker = build_reranker(settings)
    llm = ExtractiveLLM() if args.answerer == "chat" else None
    embedder.embed(["warm up"])
    with SessionLocal() as db:
        chunk_map = load_chunk_map(db, load_pages())
        warm = find_chunks(db, KNOWLEDGE_BASE_USER_ID, "warm up", DEPTH, embedder, settings, reranker)
        if reranker and warm[0].rerank_score is None:
            raise SystemExit("The reranker did not run, so this would not measure it.")
        cases = [
            score_question(
                db, q, question_text(raw[q["id"]]["title"], raw[q["id"]]["body"]), embedder, llm, settings, chunk_map, reranker
            )
            for q in chosen
        ]
    report = {
        "labels": PROVISIONAL_LABEL if args.provisional else "reviewed",
        "name": args.name,
        "split": args.split,
        "docs_commit": SOURCE["commit"],
        "question_set": hashlib.sha256(json.dumps(chosen, sort_keys=True).encode()).hexdigest()[:16],
        "unreviewed_not_scored": sum(q["split"] == args.split and q["status"] == "unreviewed" for q in questions),
        "settings": {
            "embedding": settings.embedding_backend,
            "markdown_chunking": settings.markdown_chunking,
            "retrieval_mode": settings.retrieval_mode,
            "reranker": settings.reranker_model if reranker else None,
            "chunk_size": settings.chunk_size,
            "chunk_overlap": settings.chunk_overlap,
            "chunks": len(chunk_map),
            "top_k": settings.top_k,
            "answerer": args.answerer,
            "support_limit": (settings.support_min_rerank if reranker else settings.support_min_similarity) if llm is None else None,
        },
        "summary": summarize(cases),
        "cases": cases,
    }
    directory.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"== {args.name}: {report['labels']} ==")
    print_summary(report["summary"])


if __name__ == "__main__":
    main()

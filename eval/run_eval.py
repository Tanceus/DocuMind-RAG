import argparse
import json
from pathlib import Path

from app.config import Settings, get_settings
from app.services.embedding_service import HashingEmbedder, SentenceTransformerEmbedder
from app.services.llm_service import ABSTAIN_MESSAGE, ExtractiveLLM, build_llm
from app.services.retrieval_service import RetrievedChunk, rank_chunks
from app.utils.chunking import chunk_text
from app.utils.errors import DocuMindError

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOP_K = Settings.model_fields["top_k"].default
DATASET_PATH = Path(__file__).with_name("dataset.json")
HANDBOOK_PATH = ROOT / "samples" / "employee_handbook.txt"
SPLITS = ("dev", "holdout")


def load_dataset() -> list[dict]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def build_embedder(backend: str, dim: int = 384):
    if backend == "hashing":
        return HashingEmbedder(dim)
    if backend == "sentence_transformers":
        return SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2", dim)
    raise ValueError(f"unknown backend: {backend}")


def evaluate(
    backend: str = "hashing",
    top_k: int = DEFAULT_TOP_K,
    chunk_size: int = 500,
    overlap: int = 80,
    llm=None,
    splits: tuple[str, ...] = SPLITS,
) -> dict:
    handbook = HANDBOOK_PATH.read_text(encoding="utf-8")
    parts = chunk_text(handbook, chunk_size, overlap)
    embedder = build_embedder(backend)
    vectors = embedder.embed(parts)
    stored = []
    for index, (content, vector) in enumerate(zip(parts, vectors)):
        stored.append(type("Chunk", (), {"chunk_index": index, "content": content, "embedding": vector})())
    llm = llm or ExtractiveLLM()
    cases = []
    for item in load_dataset():
        if item["split"] not in splits:
            continue
        query_vector = embedder.embed([item["question"]])[0]
        ranked = rank_chunks(stored, query_vector, top_k)
        hits = [
            RetrievedChunk(
                chunk_id=str(chunk.chunk_index),
                document_id="handbook",
                filename="employee_handbook.txt",
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=score,
            )
            for score, chunk in ranked
        ]
        retrieved_text = [hit.content for hit in hits]
        expected = item.get("expected_substring") or ""
        retrieval_hit = None if item["expect_abstain"] else any(expected.lower() in text.lower() for text in retrieved_text)
        error = None
        try:
            answer = llm.generate(item["question"], hits, history=[])
        except DocuMindError as exc:
            answer, error = "", exc.message
        if error:
            answer_ok = False
        elif item["expect_abstain"]:
            answer_ok = ABSTAIN_MESSAGE in answer
        else:
            answer_ok = all(keyword.lower() in answer.lower() for keyword in item["answer_keywords"])
        passed = answer_ok and retrieval_hit is not False
        cases.append(
            {
                "id": item["id"],
                "strict": item["strict"],
                "split": item["split"],
                "expect_abstain": item["expect_abstain"],
                "retrieval_hit": retrieval_hit,
                "answer_ok": answer_ok,
                "passed": passed,
                "answer": answer,
                "error": error,
                "notes": item.get("notes", ""),
            }
        )
    strict = [case for case in cases if case["strict"]]
    return {
        "backend": backend,
        "llm": llm.name,
        "model": getattr(llm, "model", None),
        "llm_errors": sum(case["error"] is not None for case in cases),
        "top_k": top_k,
        "chunk_count": len(parts),
        "summary": {split: _summarize(cases, split) for split in SPLITS if split in splits},
        "strict_passed": sum(case["passed"] for case in strict),
        "strict_total": len(strict),
        "failure_cases": [case for case in cases if not case["passed"]],
        "cases": cases,
    }


def _summarize(cases: list[dict], split: str) -> dict:
    """Count answers and refusals apart: always refusing would ace one and fail the other."""
    answerable = [c for c in cases if c["split"] == split and not c["expect_abstain"]]
    unanswerable = [c for c in cases if c["split"] == split and c["expect_abstain"]]
    return {
        "answerable_total": len(answerable),
        "answerable_retrieved": sum(c["retrieval_hit"] for c in answerable),
        "answerable_correct": sum(c["passed"] for c in answerable),
        "unanswerable_total": len(unanswerable),
        "unanswerable_refused": sum(c["passed"] for c in unanswerable),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the small DocuMind evaluation set")
    parser.add_argument("--backend", choices=["hashing", "sentence_transformers"], default="hashing")
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument(
        "--llm",
        choices=["extractive", "configured"],
        default="extractive",
        help="configured uses the LLM_* settings, like the API does",
    )
    parser.add_argument(
        "--split",
        choices=[*SPLITS, "all"],
        help="default: all, or dev with a chat model. Never choose prompts, models or thresholds on holdout.",
    )
    parser.add_argument("--allow-llm-calls", action="store_true", help="confirm calls that your provider may charge for")
    args = parser.parse_args(argv)

    llm = build_llm(get_settings()) if args.llm == "configured" else ExtractiveLLM()
    is_remote = not isinstance(llm, ExtractiveLLM)
    split = args.split or ("dev" if is_remote else "all")
    splits = SPLITS if split == "all" else (split,)
    if is_remote and not args.allow_llm_calls:
        calls = sum(item["split"] in splits for item in load_dataset())
        raise SystemExit(
            f"This would make {calls} calls to {get_settings().llm_model} at {get_settings().llm_api_base}, "
            "which may cost money. Add --allow-llm-calls to run it."
        )
    report = evaluate(args.backend, top_k=args.top_k, llm=llm, splits=splits)
    print(json.dumps(report, indent=2))
    if report["strict_passed"] != report["strict_total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

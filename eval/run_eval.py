import argparse
import json
from pathlib import Path

from app.services.embedding_service import HashingEmbedder, SentenceTransformerEmbedder
from app.services.llm_service import ABSTAIN_MESSAGE, ExtractiveLLM
from app.services.retrieval_service import RetrievedChunk, rank_chunks
from app.utils.chunking import chunk_text

ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = Path(__file__).with_name("dataset.json")
HANDBOOK_PATH = ROOT / "samples" / "employee_handbook.txt"


def load_dataset() -> list[dict]:
    return json.loads(DATASET_PATH.read_text(encoding="utf-8"))


def build_embedder(backend: str, dim: int = 384):
    if backend == "hashing":
        return HashingEmbedder(dim)
    if backend == "sentence_transformers":
        return SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2", dim)
    raise ValueError(f"unknown backend: {backend}")


def evaluate(backend: str = "hashing", top_k: int = 3, chunk_size: int = 500, overlap: int = 80) -> dict:
    handbook = HANDBOOK_PATH.read_text(encoding="utf-8")
    parts = chunk_text(handbook, chunk_size, overlap)
    embedder = build_embedder(backend)
    vectors = embedder.embed(parts)
    stored = []
    for index, (content, vector) in enumerate(zip(parts, vectors)):
        stored.append(type("Chunk", (), {"chunk_index": index, "content": content, "embedding": vector})())
    llm = ExtractiveLLM()
    cases = []
    for item in load_dataset():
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
        retrieval_hit = True if item["expect_abstain"] else any(expected.lower() in text.lower() for text in retrieved_text)
        answer = llm.generate(item["question"], hits, history=[])
        if item["expect_abstain"]:
            answer_ok = ABSTAIN_MESSAGE in answer
        else:
            answer_ok = all(keyword.lower() in answer.lower() for keyword in item["answer_keywords"])
        passed = retrieval_hit and answer_ok
        cases.append(
            {
                "id": item["id"],
                "strict": item["strict"],
                "retrieval_hit": retrieval_hit,
                "answer_ok": answer_ok,
                "passed": passed,
                "answer": answer,
                "notes": item.get("notes", ""),
            }
        )
    strict = [case for case in cases if case["strict"]]
    return {
        "backend": backend,
        "chunk_count": len(parts),
        "strict_passed": sum(case["passed"] for case in strict),
        "strict_total": len(strict),
        "failure_cases": [case for case in cases if not case["passed"]],
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the small DocuMind evaluation set")
    parser.add_argument("--backend", choices=["hashing", "sentence_transformers"], default="hashing")
    parser.add_argument("--top-k", type=int, default=3)
    args = parser.parse_args()
    report = evaluate(args.backend, top_k=args.top_k)
    print(json.dumps(report, indent=2))
    if report["strict_passed"] != report["strict_total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

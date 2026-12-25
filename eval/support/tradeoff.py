"""Show how the hand-over limit trades correct answers against wrong ones.

    python -m eval.support.tradeoff RESULT.json

RESULT.json is a development result made with "score --answerer support". The limit is
compared with each question's saved confidence, so no search runs again.
"""

import argparse
import json
from pathlib import Path

MAX_WRONG_SHARE = 0.20  # Of the questions that should be handed over.


def counts(cases: list[dict], limit: float) -> dict:
    answered = [case for case in cases if case["confidence"] is not None and case["confidence"] >= limit]
    return {
        "limit": limit,
        "correct": sum(case["expected"] == "answer" and case["first_correct_rank"] == 1 for case in answered),
        "wrong_section": sum(case["expected"] == "answer" and case["first_correct_rank"] != 1 for case in answered),
        "should_hand_over": sum(case["expected"] == "hand_over" for case in answered),
    }


def table(cases: list[dict]) -> list[dict]:
    """One row for each limit that changes a decision, loosest first."""
    limits = sorted({case["confidence"] for case in cases if case["confidence"] is not None})
    return [counts(cases, limit) for limit in limits]


def best_limit(cases: list[dict]) -> dict | None:
    """Most correct answers within the allowed share, then the fewest wrong ones."""
    should_hand_over = sum(case["expected"] == "hand_over" for case in cases)
    allowed = [row for row in table(cases) if row["should_hand_over"] <= MAX_WRONG_SHARE * should_hand_over]
    allowed = [row for row in allowed if row["correct"]]
    if not allowed:
        return None
    return max(allowed, key=lambda row: (row["correct"], -row["wrong_section"] - row["should_hand_over"], row["limit"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("result", type=Path)
    report = json.loads(parser.parse_args().result.read_text(encoding="utf-8"))
    if report["split"] != "dev":
        raise SystemExit("Limits are chosen on the development set only.")
    cases = report["cases"]
    answerable = sum(case["expected"] == "answer" for case in cases)
    print(f"== {report['name']}: {report['labels']} ==")
    print(f"limit   correct/{answerable}  wrong section  answered but should hand over/{len(cases) - answerable}")
    rows = table(cases)
    best = best_limit(cases)
    for row in rows[:: max(1, len(rows) // 15)] + ([best] if best else []):
        mark = "  <- best within 20%" if row is best else ""
        print(f"{row['limit']:.4f}  {row['correct']:7}  {row['wrong_section']:13}  {row['should_hand_over']:10}{mark}")
    if not best:
        print("No limit gives a correct answer while wrongly answering at most 20% of hand-over questions.")


if __name__ == "__main__":
    main()

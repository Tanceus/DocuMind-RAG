"""Accept, fix or reject each suggested label. Only reviewed questions are scored.

    python -m eval.support.review                 review the development set
    python -m eval.support.review --split unseen  review the unseen set
    python -m eval.support.review --status        show progress
    python -m eval.support.review --lock          freeze the unseen set after reviewing it

Progress is saved after every answer, so you can stop at any time.
"""

import argparse
import hashlib
import json
import textwrap
from collections import Counter

from eval.support.corpus import load_pages, page_sections, section_url
from eval.support.questions import LOCK_PATH, QUESTIONS_PATH, load_questions, load_raw, question_text, text_hash

EXPECTED = ("answer", "hand_over")


def fingerprint(questions: list[dict]) -> str:
    unseen = [q for q in questions if q["split"] == "unseen"]
    return hashlib.sha256(json.dumps(unseen, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def is_locked() -> bool:
    return LOCK_PATH.is_file()


def check_lock(questions: list[dict]) -> None:
    if not is_locked():
        raise SystemExit("The unseen set is not locked yet. Review it, then run: python -m eval.support.review --lock")
    if LOCK_PATH.read_text(encoding="utf-8").strip() != fingerprint(questions):
        raise SystemExit("The unseen set changed after it was locked.")


def lock(questions: list[dict]) -> None:
    if is_locked():
        raise SystemExit("The unseen set is already locked.")
    waiting = sum(q["split"] == "unseen" and q["status"] == "unreviewed" for q in questions)
    if waiting:
        raise SystemExit(f"{waiting} unseen questions are still unreviewed.")
    LOCK_PATH.write_text(fingerprint(questions) + "\n", encoding="utf-8")


def apply_fix(question: dict, expected: str, sections: list[str], reference: str, known: set[str]) -> None:
    """Replace the suggested label, or raise ValueError without changing it."""
    if expected not in EXPECTED:
        raise ValueError("the decision must be answer or hand_over")
    unknown = [section for section in sections if section not in known]
    if unknown:
        raise ValueError(f"not a section in the pinned docs: {', '.join(unknown)}")
    if expected == "answer" and not sections:
        raise ValueError("an answerable question needs at least one section")
    if not reference:
        raise ValueError("write a short reference answer, or the reason to hand over")
    question.update(
        expected=expected,
        sections=sections if expected == "answer" else [],
        reference=reference,
        status="fixed",
    )


def save(questions: list[dict]) -> None:
    temporary = QUESTIONS_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(questions, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(QUESTIONS_PATH)


def _show(question: dict, raw: dict, section_text: dict[str, str], position: str) -> None:
    def block(text: str, limit: int) -> str:
        lines = [part for line in text[:limit].splitlines() for part in (textwrap.wrap(line, 96) or [""])]
        return "\n".join("  " + line for line in lines)

    print("\n" + "=" * 100)
    print(f"{position}  {question['id']}  {question['created_at'][:10]}  {question['url']}")
    print("\nQUESTION\n" + block(question_text(raw["title"], raw["body"]), 1500))
    print("\nACCEPTED REPLY ON GITHUB (can be outdated)\n" + block(raw["replies"][0], 900))
    print(f"\nSUGGESTED: {question['expected'].upper()}")
    print(block(question["reference"], 900))
    for section in question["sections"]:
        print(f"\n  {section}\n  {section_url(section)}")
        print(textwrap.indent(section_text[section][:600].strip(), "    | "))


def _fix(question: dict, known: set[str]) -> bool:
    print("Press Enter to keep a value.")
    expected = input(f"  answer or hand_over [{question['expected']}]: ").strip() or question["expected"]
    sections = question["sections"]
    if expected == "answer":
        typed = input(f"  sections, separated by spaces [{' '.join(sections)}]: ").split()
        sections = typed or sections
    reference = input("  reference answer or reason: ").strip() or question["reference"]
    try:
        apply_fix(question, expected, sections, reference, known)
    except ValueError as error:
        print(f"  Not saved: {error}")
        return False
    return True


def review(questions: list[dict], split: str) -> None:
    raw = load_raw()
    section_text = {
        section.id: text[section.start : section.end]
        for page, text in load_pages().items()
        for section in page_sections(page, text)
    }
    waiting = [q for q in questions if q["split"] == split and q["status"] == "unreviewed"]
    for number, question in enumerate(waiting, 1):
        entry = raw.get(question["id"])
        if entry is None or text_hash(entry) != question["text_hash"]:
            print(f"\n{question['id']}: the post is missing or was edited since it was labelled. Check {question['url']}")
            if entry is None:
                continue
        _show(question, entry, section_text, f"[{number}/{len(waiting)}]")
        while True:
            choice = input("\n[a]ccept  [f]ix  [r]eject  [s]kip  [q]uit > ").strip().lower()
            if choice == "q":
                return
            if choice == "s":
                break
            if choice == "a":
                question["status"] = "accepted"
            elif choice == "r":
                question["status"] = "rejected"
            elif choice != "f" or not _fix(question, set(section_text)):
                continue
            save(questions)
            break
    print("\nNothing left to review in this set." if not waiting else "\nEnd of this set.")


def print_status(questions: list[dict]) -> None:
    for split in ("dev", "unseen"):
        chosen = [q for q in questions if q["split"] == split]
        statuses = Counter(q["status"] for q in chosen)
        expected = Counter(q["expected"] for q in chosen if q["status"] != "rejected")
        print(f"{split:7} {len(chosen)} questions  {dict(statuses)}  {dict(expected)}")
    print("unseen set:", "locked" if is_locked() else "not locked")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", choices=("dev", "unseen"), default="dev")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--lock", action="store_true")
    args = parser.parse_args()
    questions = load_questions()
    if args.lock:
        lock(questions)
        print(f"Locked. Commit {LOCK_PATH.name} and {QUESTIONS_PATH.name}.")
    elif args.status:
        print_status(questions)
    elif args.split == "unseen" and is_locked():
        raise SystemExit("The unseen set is locked.")
    else:
        review(questions, args.split)
    if not args.status:
        print_status(questions)


if __name__ == "__main__":
    main()

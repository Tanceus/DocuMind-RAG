"""The committed question set, and the raw text of each question from data/."""

import hashlib
import json
import re
from pathlib import Path

from eval.support.fetch_questions import RAW_PATH

QUESTIONS_PATH = Path(__file__).with_name("questions.json")
LOCK_PATH = Path(__file__).with_name("unseen.lock")
MAX_QUESTION_CHARS = 2000  # The API's own limit.


def question_text(title: str, body: str) -> str:
    """What a user would type: the title and description, without the form around them."""
    parts = re.split(r"^### (.+?)[ \t]*$", body.replace("\r\n", "\n"), flags=re.M)
    fields = {name.strip(): text for name, text in zip(parts[1::2], parts[2::2])}
    description = fields.get("Description", body)
    description = re.sub(r"<!--.*?-->", " ", description, flags=re.S)
    description = re.sub(r"^(`{3,}|~{3,}).*?^\1[ \t]*$", " ", description, flags=re.M | re.S)
    description = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img[^>]*>", " ", description)
    description = re.sub(r"[ \t]+", " ", description)
    description = re.sub(r"\s*\n\s*", "\n", description).strip()
    return f"{title.strip()}\n{description}"[:MAX_QUESTION_CHARS].strip()


def load_raw() -> dict[str, dict]:
    if not RAW_PATH.is_file():
        raise SystemExit("The raw posts are missing. Run: python -m eval.support.fetch_questions")
    return {entry["id"]: entry for entry in json.loads(RAW_PATH.read_text(encoding="utf-8"))}


def text_hash(entry: dict) -> str:
    return hashlib.sha256(question_text(entry["title"], entry["body"]).encode()).hexdigest()[:16]


def load_questions() -> list[dict]:
    return json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))

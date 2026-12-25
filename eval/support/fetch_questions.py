"""Read answered questions from the FastAPI repository through your gh login.

Read-only: it sends GraphQL queries and never a mutation. Author names are not
requested, and @mentions are removed. Raw posts stay in data/, which Git ignores.
"""

import argparse
import json
import re
import subprocess

from eval.support.corpus import DATA, SOURCE

RAW_PATH = DATA / "raw_questions.json"

DISCUSSIONS = """query($after: String) { repository(owner: "fastapi", name: "fastapi") {
  page: discussions(first: 50, after: $after, answered: true, orderBy: {field: CREATED_AT, direction: DESC}) {
    pageInfo { endCursor hasNextPage }
    nodes { number url title body createdAt category { name } answer { body } } } } }"""
ISSUES = """query($after: String) { repository(owner: "fastapi", name: "fastapi") {
  page: issues(first: 50, after: $after, states: CLOSED, orderBy: {field: CREATED_AT, direction: DESC}) {
    pageInfo { endCursor hasNextPage }
    nodes { number url title body createdAt stateReason comments(first: 6) { nodes { body } } } } } }"""


def without_mentions(text: str) -> str:
    # Decorators such as @app.get are code, not people.
    return re.sub(r"(?<![\w.`])@(?!(?:app|router|\w+\.)\b)([A-Za-z\d](?:[A-Za-z\d-]{1,38}))(?![\w.(])", "@user", text)


def _query(query: str, limit: int) -> list[dict]:
    nodes: list[dict] = []
    after = None
    while len(nodes) < limit:
        command = ["gh", "api", "graphql", "-f", f"query={query}"]
        if after:
            command += ["-f", f"after={after}"]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
        page = json.loads(result.stdout)["data"]["repository"]["page"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return nodes[:limit]


def _entry(kind: str, node: dict, replies: list[str]) -> dict:
    return {
        "id": f"{kind}-{node['number']}",
        "url": node["url"],
        "created_at": node["createdAt"],
        "title": without_mentions(node["title"]),
        "body": without_mentions(node["body"]),
        "replies": [without_mentions(reply) for reply in replies],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discussions", type=int, default=900)
    parser.add_argument("--issues", type=int, default=100)
    args = parser.parse_args()
    entries = [
        _entry("discussion", node, [node["answer"]["body"]])
        for node in _query(DISCUSSIONS, args.discussions)
        if node["category"]["name"] == "Questions"
    ]
    for node in _query(ISSUES, args.issues):
        replies = [comment["body"] for comment in node["comments"]["nodes"]]
        if replies:
            entries.append(_entry("issue", node, replies))
    DATA.mkdir(parents=True, exist_ok=True)
    RAW_PATH.write_text(json.dumps(entries, indent=1, ensure_ascii=False), encoding="utf-8")
    dates = sorted(entry["created_at"][:10] for entry in entries)
    print(f"{len(entries)} posts from {SOURCE['repository']}, {dates[0]} to {dates[-1]}, saved to {RAW_PATH}")


if __name__ == "__main__":
    main()

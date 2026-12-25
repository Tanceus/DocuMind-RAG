"""The English FastAPI docs at one pinned commit.

Download them once with: python -m eval.support.corpus
They are stored in data/, which Git and Docker ignore.
"""

import io
import json
import re
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from app.utils.chunking import normalize_text

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "support"
DOCS_DIR = DATA / "docs"
SOURCE = json.loads(Path(__file__).with_name("source.json").read_text(encoding="utf-8"))

# Pages that hold no guidance of their own: banners, people and link lists, the changelog,
# and API reference stubs whose text is generated from Python docstrings at build time.
EXCLUDED = {
    "_llm-test.md",
    "agent-banner.md",
    "translation-banner.md",
    "external-links.md",
    "fastapi-people.md",
    "newsletter.md",
    "release-notes.md",
}
EXCLUDED_DIRS = ("reference/",)

_INCLUDE = re.compile(r"^(?P<indent>[ \t]*)\{\*\s*(?P<path>\S+)(?P<options>[^}]*)\*\}[ \t]*$", re.M)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*(?:\{\s*#([\w-]+)\s*\})?\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")


@dataclass(frozen=True)
class Section:
    page: str
    anchor: str
    heading: str
    start: int
    end: int

    @property
    def id(self) -> str:
        return f"{self.page}#{self.anchor}"


def is_included(page: str) -> bool:
    return page.endswith(".md") and page not in EXCLUDED and not page.startswith(EXCLUDED_DIRS)


def page_url(page: str) -> str:
    path = page.removesuffix(".md")
    path = "" if path == "index" else path.removesuffix("/index") + "/"
    return SOURCE["site"] + path


def section_url(section_id: str) -> str:
    page, _, anchor = section_id.partition("#")
    return f"{page_url(page)}#{anchor}"


def expand_includes(text: str, files: dict[str, str]) -> str:
    """Insert the example code that the docs website shows in place of {* path *}."""

    def replace(match: re.Match) -> str:
        parts = [part for part in PurePosixPath(match["path"]).parts if part != ".."]
        lines = files["/".join(parts)].rstrip("\n").split("\n")
        selection = re.search(r"\bln\[([\d:,\s]+)\]", match["options"])
        if selection:
            picked: list[str] = []
            for item in selection[1].split(","):
                first, _, last = item.strip().partition(":")
                picked += lines[int(first) - 1 : int(last or first)]
            lines = picked
        indent = match["indent"]
        return "\n".join(f"{indent}{line}".rstrip() for line in ["```python", *lines, "```"])

    return _INCLUDE.sub(replace, text)


def load_pages(directory: Path = DOCS_DIR) -> dict[str, str]:
    """Page path -> text, cleaned the same way ingestion cleans it so offsets match."""
    if not directory.is_dir():
        raise SystemExit("The FastAPI docs are missing. Run: python -m eval.support.corpus")
    return {
        path.relative_to(directory).as_posix(): normalize_text(path.read_text(encoding="utf-8"))
        for path in sorted(directory.rglob("*.md"))
    }


def page_sections(page: str, text: str) -> list[Section]:
    """Each heading with the text up to the next heading of any level."""
    found: list[tuple[str, str, int]] = []
    fence = None
    offset = 0
    for line in text.split("\n"):
        marker = _FENCE.match(line)
        if marker and fence is None:
            fence = marker[1]
        elif marker and line.strip().startswith(fence) and not line.strip().strip(fence[0]):
            fence = None
        elif fence is None and (heading := _HEADING.match(line)):
            title = heading[2]
            anchor = heading[3] or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            found.append((anchor, title, offset))
        offset += len(line) + 1
    ends = [start for _, _, start in found[1:]] + [len(text)]
    return [Section(page, anchor, title, start, end) for (anchor, title, start), end in zip(found, ends)]


def extract(archive: bytes) -> tuple[dict[str, str], str]:
    """Read the pages and the licence from the repository archive, in memory."""
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            path = member.name.partition("/")[2]
            wanted = path == "LICENSE" or path.startswith(("docs_src/", "fastapi/")) or (
                path.startswith(SOURCE["docs_path"]) and path.endswith(".md")
            )
            if member.isfile() and wanted:
                files[path] = tar.extractfile(member).read().decode("utf-8", errors="replace")
    prefix = SOURCE["docs_path"] + "/"
    pages = {
        path.removeprefix(prefix): expand_includes(text, files)
        for path, text in files.items()
        if path.startswith(prefix) and is_included(path.removeprefix(prefix))
    }
    return pages, files["LICENSE"]


def main() -> None:
    import httpx

    url = f"https://codeload.github.com/{SOURCE['repository']}/tar.gz/{SOURCE['commit']}"
    response = httpx.get(url, timeout=120, follow_redirects=True)
    response.raise_for_status()
    pages, licence = extract(response.content)
    for page, text in pages.items():
        if ".." in PurePosixPath(page).parts:
            raise SystemExit(f"unsafe path in archive: {page}")
        target = DOCS_DIR / page
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    (DATA / "LICENSE-fastapi").write_text(licence, encoding="utf-8")
    print(f"{len(pages)} pages from {SOURCE['repository']}@{SOURCE['commit'][:12]} saved to {DOCS_DIR}")


if __name__ == "__main__":
    main()

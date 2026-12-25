"""Split Markdown by heading into passages that fit the embedding model."""

import re
from collections.abc import Callable
from dataclasses import dataclass

# Tokens kept free for the heading path, so long headings cannot crowd out the text.
MAX_HEADING_SHARE = 4

# An anchor becomes part of a link, so only letters, digits, "_" and "-" are accepted.
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)(?:[ \t]*\{[ \t]*#([\w-]+)[ \t]*\})?[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")


@dataclass(frozen=True)
class Heading:
    level: int
    title: str
    anchor: str
    start: int
    body_start: int


@dataclass(frozen=True)
class Passage:
    content: str
    title: str | None = None
    heading_path: str | None = None
    anchor: str | None = None

    @property
    def embed_text(self) -> str:
        """What the model reads: the headings give a short passage its context."""
        return f"{self.heading_path}\n\n{self.content}" if self.heading_path else self.content


def _lines_with_fences(text: str):
    """Yield (offset, line, is_code). Fence lines count as code."""
    fence = None
    offset = 0
    for line in text.split("\n"):
        marker = _FENCE.match(line)
        if fence is None and marker:
            fence = marker[1]
            yield offset, line, True
        elif fence is not None:
            yield offset, line, True
            if marker and line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = None
        else:
            yield offset, line, False
        offset += len(line) + 1


def parse_headings(text: str) -> list[Heading]:
    found = []
    for offset, line, is_code in _lines_with_fences(text):
        match = None if is_code else _HEADING.match(line)
        if match:
            title = match[2].strip()
            anchor = match[3] or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            found.append(Heading(len(match[1]), title, anchor, offset, offset + len(line) + 1))
    return found


def split_markdown(text: str, count_tokens: Callable[[str], int], max_tokens: int) -> list[Passage]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    headings = parse_headings(text)
    title = headings[0].title if headings else None
    passages = []
    intro = text[: headings[0].start] if headings else text
    for body in _split_body(intro, count_tokens, max_tokens):
        passages.append(Passage(body))

    parents: list[Heading] = []
    for index, heading in enumerate(headings):
        parents = [parent for parent in parents if parent.level < heading.level] + [heading]
        path = _fit(" > ".join(_plain(parent.title) for parent in parents), count_tokens, max_tokens // MAX_HEADING_SHARE)
        end = headings[index + 1].start if index + 1 < len(headings) else len(text)
        room = max_tokens - count_tokens(path)
        for body in _split_body(text[heading.body_start : end], count_tokens, room):
            passages.append(Passage(body, _plain(title), path, heading.anchor))
    return passages


def _plain(title: str) -> str:
    return re.sub(r"`|<[^>]+>", "", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", title)).strip()


def _fit(path: str, count_tokens: Callable[[str], int], limit: int) -> str:
    """Drop the outermost headings, then words, until the path fits."""
    parts = path.split(" > ")
    while len(parts) > 1 and count_tokens(" > ".join(parts)) > limit:
        parts.pop(0)
    words = " > ".join(parts).split(" ")
    while len(words) > 1 and count_tokens(" ".join(words)) > limit:
        words.pop()
    return " ".join(words)


def _split_body(text: str, count_tokens: Callable[[str], int], limit: int) -> list[str]:
    pieces = []
    for block, is_code in _blocks(text):
        if count_tokens(block) <= limit:
            pieces.append((block, "\n\n"))
        else:
            separator = "\n" if is_code else " "
            units = block.split("\n") if is_code else re.split(r"(?<=[.!?:])\s+|\n", block)
            pieces += [(part, "\n\n") for part in _pack_units(units, separator, count_tokens, limit)]
    chunks: list[str] = []
    for piece, separator in pieces:
        joined = f"{chunks[-1]}{separator}{piece}" if chunks else piece
        if chunks and count_tokens(joined) <= limit:
            chunks[-1] = joined
        else:
            chunks.append(piece)
    return chunks


def _blocks(text: str) -> list[tuple[str, bool]]:
    """Paragraphs and whole code blocks, in order."""
    blocks: list[tuple[list[str], bool]] = []
    current: list[str] = []
    current_is_code = False
    for _, line, is_code in _lines_with_fences(text):
        if is_code != current_is_code or (not is_code and not line.strip()):
            blocks.append((current, current_is_code))
            current, current_is_code = [], is_code
        if is_code or line.strip():
            current.append(line)
    blocks.append((current, current_is_code))
    return [("\n".join(lines).strip("\n"), is_code) for lines, is_code in blocks if "".join(lines).strip()]


def _pack_units(units: list[str], separator: str, count_tokens: Callable[[str], int], limit: int) -> list[str]:
    """Join lines or sentences up to the limit. Cut a unit only if it is too long alone."""
    parts: list[str] = []
    for unit in units:
        joined = f"{parts[-1]}{separator}{unit}" if parts else unit
        if parts and count_tokens(joined) <= limit:
            parts[-1] = joined
            continue
        while count_tokens(unit) > limit:
            size = _longest_prefix(unit, count_tokens, limit)
            parts.append(unit[:size].rstrip())
            unit = unit[size:].lstrip()
        if unit.strip():
            parts.append(unit)
    return [part for part in parts if part.strip()]


def _longest_prefix(text: str, count_tokens: Callable[[str], int], limit: int) -> int:
    low, high = 1, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if count_tokens(text[:middle]) <= limit:
            low = middle
        else:
            high = middle - 1
    space = text.rfind(" ", low // 2, low)
    return space if space > 0 else low

import re

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models.tables import Chunk
from app.services.embedding_service import HashingEmbedder
from app.services.knowledge_base import replace_knowledge_base
from app.utils.markdown import parse_headings, split_markdown

count = HashingEmbedder().count_tokens

PAGE = """# Query `Parameters` { #query-parameters }

Intro text.

```python
# not a heading
def read(q: str):
    return q
```

## Defaults { #defaults }

They are optional.

### More [details](x.md)

Deep text.

## Last

End."""


def test_passages_follow_headings_and_keep_their_path():
    passages = split_markdown(PAGE, count, 100)
    assert [(p.anchor, p.heading_path) for p in passages] == [
        ("query-parameters", "Query Parameters"),
        ("defaults", "Query Parameters > Defaults"),
        ("more-details-x-md", "Query Parameters > Defaults > More details"),
        ("last", "Query Parameters > Last"),
    ]
    assert {p.title for p in passages} == {"Query Parameters"}
    assert "    return q\n```" in passages[0].content
    assert passages[1].embed_text == "Query Parameters > Defaults\n\nThey are optional."


def test_a_code_block_stays_whole_when_it_fits():
    code = "```python\n" + "\n".join(f"value_{n} = {n}" for n in range(10)) + "\n```"
    text = "# T\n\n" + "word " * 30 + "\n\n" + code + "\n\n" + "word " * 30
    passages = split_markdown(text, count, 60)
    assert any(code in p.content for p in passages)


def test_nothing_is_longer_than_the_model_reads_and_nothing_is_lost():
    text = (
        "Before any heading.\n\n# " + "Very long heading " * 40 + "\n\n" + "A sentence here. " * 200
        + "\n\n```\n" + "\n".join(f"line {n} = call(a, b)" for n in range(200)) + "\n```\n\n" + "x." * 900
    )
    passages = split_markdown(text, count, 80)
    assert max(count(p.embed_text) for p in passages) <= 80
    body = re.sub(r"\s", "", re.sub(r"^# .*$", "", text, flags=re.M))
    assert re.sub(r"\s", "", "".join(p.content for p in passages)) == body


def test_headings_inside_code_are_ignored_and_offsets_are_right():
    headings = parse_headings(PAGE)
    assert [h.level for h in headings] == [1, 2, 3, 2]
    assert all(PAGE[h.start] == "#" for h in headings)


def test_an_anchor_cannot_carry_another_link():
    [heading] = parse_headings("# Title { #x](https://evil.example) }")
    assert re.fullmatch(r"[a-z0-9-]+", heading.anchor)


def test_a_markdown_upload_stores_its_headings(client, auth_header, db):
    files = {"file": ("guide.md", PAGE.encode(), "text/markdown")}
    response = client.post("/documents", headers=auth_header, files=files)
    assert response.status_code == 201
    chunk = db.scalar(select(Chunk).where(Chunk.chunk_index == 1))
    assert (chunk.title, chunk.heading_path) == ("Query Parameters", "Query Parameters > Defaults")
    assert chunk.section_url == "guide.md#defaults"
    text_file = {"file": ("plain.txt", b"# Not a heading here", "text/plain")}
    client.post("/documents", headers=auth_header, files=text_file)
    assert db.scalar(select(Chunk.heading_path).where(Chunk.filename == "plain.txt")) is None


def test_binary_markdown_is_refused(client, auth_header):
    files = {"file": ("guide.md", b"# A\x00", "text/markdown")}
    assert client.post("/documents", headers=auth_header, files=files).status_code == 400


@pytest.mark.parametrize("enabled, link", [(True, "https://docs.example/p.md#query-parameters"), (False, None)])
def test_the_chunker_can_be_switched(db, monkeypatch, enabled, link):
    monkeypatch.setattr(get_settings(), "markdown_chunking", enabled)
    replace_knowledge_base(db, HashingEmbedder(384), {"p.md": PAGE}, lambda page, a: f"https://docs.example/{page}#{a}")
    assert db.scalar(select(Chunk.section_url).where(Chunk.chunk_index == 0)) == link

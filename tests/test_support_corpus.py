"""No network and no downloaded docs: these use small made-up pages."""

import pytest

from app.utils.chunking import chunk_text, normalize_text
from eval.support.corpus import expand_includes, is_included, page_sections, section_url
from eval.support.questions import question_text
from eval.support.fetch_questions import without_mentions

PAGE = """# Query Parameters { #query-parameters }

Intro.

```python
# not a heading
```

## Defaults { #defaults }

Defaults are optional.

### Without an anchor!

Last."""


def test_sections_follow_headings_and_skip_code_comments():
    sections = page_sections("tutorial/query-params.md", PAGE)
    assert [s.anchor for s in sections] == ["query-parameters", "defaults", "without-an-anchor"]
    assert "".join(PAGE[s.start : s.end] for s in sections) == PAGE
    assert PAGE[sections[1].start :].startswith("## Defaults")


def test_section_links_match_the_docs_site():
    assert section_url("tutorial/query-params.md#defaults") == (
        "https://fastapi.tiangolo.com/tutorial/query-params/#defaults"
    )
    assert section_url("index.md#license") == "https://fastapi.tiangolo.com/#license"
    assert section_url("advanced/index.md#x") == "https://fastapi.tiangolo.com/advanced/#x"


def test_example_code_is_inserted_with_the_selected_lines():
    files = {"docs_src/a.py": "one\ntwo\nthree\nfour\n"}
    assert expand_includes("{* ../../docs_src/a.py hl[1] *}", files) == "```python\none\ntwo\nthree\nfour\n```"
    assert expand_includes("{* ../../docs_src/a.py ln[1,3:4] hl[1] *}", files) == "```python\none\nthree\nfour\n```"
    with pytest.raises(KeyError):
        expand_includes("{* ../../docs_src/missing.py *}", files)


def test_pages_without_guidance_are_left_out():
    assert is_included("tutorial/cors.md")
    assert not any(map(is_included, ["release-notes.md", "reference/request.md", "img/logo.png"]))


def test_question_text_keeps_the_description_only():
    body = "### First Check\n- [x] done\n### Example Code\n```python\nx\n```\n### Description\nWhy <!-- hint --> 422?\n```\ntrace\n```\n### Operating System\nLinux"
    assert question_text("Form fails", body) == "Form fails\nWhy 422?"
    assert len(question_text("t", "word " * 1000)) <= 2000


def test_mentions_are_removed_but_decorators_are_kept():
    assert without_mentions("thanks @someone-1, use @app.get and a@b.com") == "thanks @user, use @app.get and a@b.com"


def test_normalized_pages_are_what_ingestion_chunks():
    page = normalize_text(PAGE)
    assert chunk_text(page) == chunk_text(PAGE)

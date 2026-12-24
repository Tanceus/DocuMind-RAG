import pytest

from app.utils.chunking import chunk_text, normalize_text


def test_empty_text_returns_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("   \n\n  ") == []


def test_short_text_is_one_chunk():
    assert chunk_text("Refunds are allowed within 30 days.") == ["Refunds are allowed within 30 days."]


def test_normalizes_whitespace():
    assert normalize_text("a   b\r\nc") == "a b\nc"


def test_does_not_merge_paragraphs_that_exceed_the_budget():
    first = "REFUND " + ("alpha " * 40)
    second = "AUSTIN " + ("beta " * 40)
    chunks = chunk_text(f"{first}\n\n{second}", chunk_size=120, overlap=20)
    assert any("REFUND" in chunk and "AUSTIN" not in chunk for chunk in chunks)
    assert any("AUSTIN" in chunk and "REFUND" not in chunk for chunk in chunks)
    assert all(len(chunk) <= 120 for chunk in chunks)


def test_packs_short_paragraphs():
    assert chunk_text("one\n\ntwo", chunk_size=50, overlap=10) == ["one\n\ntwo"]


def test_long_paragraph_uses_overlap():
    chunks = chunk_text("a" * 250, chunk_size=100, overlap=20)
    assert len(chunks) >= 3
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert chunks[0][-20:] == chunks[1][:20]


def test_invalid_overlap_is_rejected():
    with pytest.raises(ValueError):
        chunk_text("hello", chunk_size=10, overlap=10)

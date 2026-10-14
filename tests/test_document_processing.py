import pytest

from app.services.document_service import extract_text, validate_upload
from app.utils.errors import DocuMindError
from tests.pdf_util import build_simple_pdf


def test_extracts_txt():
    text = extract_text("notes.txt", b"Refunds are allowed within 30 days.")
    assert "30 days" in text


def test_extracts_pdf_text():
    payload = build_simple_pdf("Refunds are allowed within 30 days.")
    text = extract_text("policy.pdf", payload)
    assert "30" in text
    assert "days" in text


def test_rejects_invalid_extension():
    with pytest.raises(DocuMindError):
        validate_upload("malware.exe", b"hello", max_bytes=100)


def test_rejects_empty_file():
    with pytest.raises(DocuMindError):
        validate_upload("notes.txt", b"", max_bytes=100)


def test_rejects_oversized_file():
    with pytest.raises(DocuMindError) as caught:
        validate_upload("notes.txt", b"x" * 50, max_bytes=20)
    assert caught.value.status_code == 413


def test_rejects_binary_disguised_as_txt():
    with pytest.raises(DocuMindError):
        validate_upload("notes.txt", b"hello\x00world", max_bytes=100)


def test_strips_path_from_filename():
    assert validate_upload("../../secret.txt", b"hello", max_bytes=100) == "secret.txt"


def test_rejects_pdf_with_no_text():
    payload = build_simple_pdf("")
    with pytest.raises(DocuMindError):
        extract_text("blank.pdf", payload)


def test_rejects_corrupt_pdf():
    with pytest.raises(DocuMindError):
        extract_text("broken.pdf", b"%PDF-1.4 this is not a real pdf")

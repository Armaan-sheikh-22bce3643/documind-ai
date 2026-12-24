import pytest

from app.chunking import TextChunk, chunk_pages
from app.pdf import PDFPage


def test_chunking_preserves_overlap_and_source_pages():
    pages = [PDFPage(1, "abcdefghijk"), PDFPage(2, ""), PDFPage(3, "last page")]

    assert chunk_pages(pages, size=6, overlap=2) == [
        TextChunk(1, "abcdef"),
        TextChunk(1, "efghij"),
        TextChunk(1, "ijk"),
        TextChunk(3, "last p"),
        TextChunk(3, "page"),
    ]


def test_exact_size_page_has_no_redundant_chunk():
    assert chunk_pages([PDFPage(2, "abcd")], size=4, overlap=3) == [TextChunk(2, "abcd")]


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (3, -1), (3, 3)])
def test_invalid_chunk_settings(size, overlap):
    with pytest.raises(ValueError, match="Chunk overlap"):
        chunk_pages([PDFPage(1, "sample")], size, overlap)

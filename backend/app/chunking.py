from collections.abc import Iterable
from dataclasses import dataclass

from .pdf import PDFLimitExceeded, PDFPage


@dataclass(frozen=True)
class TextChunk:
    page_number: int
    text: str


def chunk_pages(
    pages: Iterable[PDFPage], size: int, overlap: int, *, max_chunks: int | None = None,
) -> list[TextChunk]:
    if not 0 <= overlap < size:
        raise ValueError("Chunk overlap must be nonnegative and smaller than chunk size.")

    chunks = []
    for page in pages:
        for start in range(0, len(page.text), size - overlap):
            end = start + size
            text = page.text[start:end].strip()
            if text:
                if max_chunks is not None and len(chunks) >= max_chunks:
                    raise PDFLimitExceeded("The PDF produces more than the allowed number of chunks.")
                chunks.append(TextChunk(page.number, text))
            if end >= len(page.text):
                break
    return chunks

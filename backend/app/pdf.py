from dataclasses import dataclass
from threading import Lock

import pymupdf


class InvalidPDF(Exception):
    pass


class UnsupportedDocumentType(InvalidPDF):
    pass


class PDFLimitExceeded(InvalidPDF):
    pass


@dataclass(frozen=True)
class PDFPage:
    number: int
    text: str


# PyMuPDF calls must not run concurrently in different threads.
pdf_lock = Lock()
# Native diagnostics can contain data from the uploaded file.
pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


def extract_pages(
    contents: bytes, *, max_pages: int = 200, max_text_chars: int = 300_000,
) -> list[PDFPage]:
    if b"%PDF-" not in contents[:1024]:
        raise UnsupportedDocumentType("The upload is not a PDF.")

    try:
        with pdf_lock, pymupdf.open(stream=contents, filetype="pdf") as document:
            if not document.is_pdf:
                raise UnsupportedDocumentType("The upload is not a PDF.")
            if document.needs_pass:
                raise InvalidPDF("Password-protected PDFs cannot be read.")
            if document.is_repaired:
                raise InvalidPDF("The PDF is damaged and could not be processed.")
            if document.page_count > max_pages:
                raise PDFLimitExceeded("The PDF exceeds the page limit.")
            pages = []
            total = 0
            for page in document:
                text = page.get_text(sort=True)
                total += len(text)
                if total > max_text_chars:
                    raise PDFLimitExceeded("The PDF exceeds the extracted text limit.")
                pages.append(PDFPage(page.number + 1, " ".join(text.split())))
    except (RuntimeError, ValueError, OverflowError) as exc:
        raise InvalidPDF("The PDF is damaged and could not be processed.") from exc

    if not any(page.text for page in pages):
        raise InvalidPDF("The PDF contains no extractable text.")
    return pages

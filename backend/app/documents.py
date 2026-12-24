from asyncio import timeout
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from unicodedata import category, normalize
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .chunking import chunk_pages
from .embeddings import EMBEDDING_DIMENSION, OllamaEmbeddingService, get_embedding_service
from .limits import bounded_setting
from .pdf import InvalidPDF, PDFLimitExceeded, UnsupportedDocumentType, extract_pages
from .repository import Repository

router = APIRouter(prefix="/api/documents", tags=["documents"])
MAX_MULTIPART_HEADERS = 8 * 1024


class PDFMultipartParser(MultiPartParser):
    def on_part_begin(self) -> None:
        self.header_bytes = 0
        super().on_part_begin()

    def _count_header(self, size: int) -> None:
        self.header_bytes += size
        if self.header_bytes > MAX_MULTIPART_HEADERS:
            raise MultiPartException("Multipart headers exceed the upload limit.")

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_field(data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count_header(end - start)
        super().on_header_value(data, start, end)


class DocumentUploadResponse(BaseModel):
    document_id: UUID
    filename: str
    page_count: int
    chunk_count: int
    embedding_model: str
    embedding_dimension: int
    status: Literal["processed"] = "processed"


class DocumentMetadata(BaseModel):
    document_id: UUID
    filename: str
    page_count: int
    chunk_count: int
    embedding_model: str
    created_at: datetime


class LibraryStats(BaseModel):
    document_count: int
    indexed_page_count: int
    indexed_chunk_count: int


@router.get("", responses={503: {"description": "Database unavailable"}})
def list_documents(repository: Repository) -> list[DocumentMetadata]:
    return [DocumentMetadata.model_validate(row) for row in repository.list_documents()]


@router.get("/stats", responses={503: {"description": "Database unavailable"}})
def library_stats(repository: Repository) -> LibraryStats:
    return LibraryStats.model_validate(repository.library_stats())


@router.get(
    "/{document_id}",
    responses={404: {"description": "Document not found"}, 503: {"description": "Database unavailable"}},
)
def get_document(document_id: UUID, repository: Repository) -> DocumentMetadata:
    document = repository.get_document(document_id)
    if document is None:
        raise HTTPException(404, "Document not found.")
    return DocumentMetadata.model_validate(document)


async def _read_upload(request: Request, max_bytes: int) -> tuple[str, bytes]:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "multipart/form-data":
        raise HTTPException(415, "The upload must use multipart/form-data.")

    too_large = "The PDF exceeds the maximum upload size."
    body_limit = max_bytes + 64 * 1024
    length = request.headers.get("content-length")
    if length and length.isdecimal() and int(length) > body_limit:
        raise HTTPException(413, too_large)

    async def bounded_stream() -> AsyncIterator[bytes]:
        # Allow room for multipart headers while bounding the bytes fed to the parser.
        received = 0
        async for data in request.stream():
            received += len(data)
            if received > body_limit:
                raise HTTPException(413, too_large)
            yield data

    parser = PDFMultipartParser(request.headers, bounded_stream(), max_files=1, max_fields=0)
    try:
        async with timeout(30):
            form = await parser.parse()
    except MultiPartException:
        raise HTTPException(400, "Provide one PDF in the 'file' field.") from None
    except TimeoutError:
        raise HTTPException(408, "The upload took too long to arrive.") from None

    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(400, "Provide one PDF in the 'file' field.")
        if file.size == 0:
            raise HTTPException(400, "The uploaded file is empty.")
        if file.size is not None and file.size > max_bytes:
            raise HTTPException(413, too_large)
        contents = await file.read(max_bytes + 1)
        if len(contents) > max_bytes:
            raise HTTPException(413, too_large)
        filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
        filename = "".join(
            char for char in normalize("NFC", filename) if category(char) not in {"Cc", "Cf", "Cs"}
        ).strip(" .")
        if len(filename) > 200:
            raise HTTPException(400, "Use a PDF filename of at most 200 characters.")
        return filename or "document.pdf", contents
    finally:
        await form.close()


@router.post(
    "/upload",
    response_model=DocumentUploadResponse,
    responses={
        400: {"description": "Missing file, empty upload, or unreadable PDF"},
        408: {"description": "The upload took too long"},
        413: {"description": "Upload exceeds maximum size"},
        415: {"description": "Unsupported upload format or file type"},
        502: {"description": "Invalid response from Ollama"},
        503: {"description": "Ollama, the embedding model, or the database is unavailable"},
        504: {"description": "Ollama request timed out"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    },
                },
            },
        },
    },
)
async def upload_document(
    request: Request,
    embeddings: Annotated[OllamaEmbeddingService, Depends(get_embedding_service)],
    repository: Repository,
) -> DocumentUploadResponse:
    max_bytes = bounded_setting("MAX_PDF_UPLOAD_BYTES", 10 * 1024 * 1024, 1, 50 * 1024 * 1024)
    max_pages = bounded_setting("MAX_PDF_PAGES", 200, 1, 1000)
    max_text = bounded_setting("MAX_PDF_TEXT_CHARS", 300_000, 1, 1_000_000)
    max_chunks = bounded_setting("MAX_PDF_CHUNKS", 512, 1, 1024)
    chunk_size = bounded_setting("PDF_CHUNK_SIZE", 800, 1, 2000)
    overlap = bounded_setting("PDF_CHUNK_OVERLAP", 100, 0, chunk_size - 1)
    filename, contents = await _read_upload(request, max_bytes)
    try:
        pages = await run_in_threadpool(extract_pages, contents, max_pages=max_pages, max_text_chars=max_text)
        del contents
        chunks = chunk_pages(pages, size=chunk_size, overlap=overlap, max_chunks=max_chunks)
        page_count = len(pages)
        del pages
    except UnsupportedDocumentType as exc:
        raise HTTPException(415, str(exc)) from None
    except PDFLimitExceeded as exc:
        raise HTTPException(413, str(exc)) from None
    except InvalidPDF as exc:
        raise HTTPException(400, str(exc)) from None

    try:
        async with timeout(600):
            vectors = await embeddings.embed_texts([chunk.text for chunk in chunks])
    except TimeoutError:
        raise HTTPException(504, "PDF indexing timed out. Try a smaller document.") from None
    document_id = await run_in_threadpool(
        repository.save_document,
        filename=filename,
        page_count=page_count,
        embedding_model=embeddings.model,
        chunks=chunks,
        vectors=vectors,
    )

    return DocumentUploadResponse(
        document_id=document_id,
        filename=filename,
        page_count=page_count,
        chunk_count=len(chunks),
        embedding_model=embeddings.model,
        embedding_dimension=EMBEDDING_DIMENSION,
    )

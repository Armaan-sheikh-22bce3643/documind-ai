import json
from functools import partial
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.embeddings import EMBEDDING_DIMENSION
from app.main import app
from app.repository import DocumentRepository, get_repository

UPLOAD = "/api/documents/upload"


def make_pdf(*pages, password=None):
    with pymupdf.open() as document:
        for text in pages:
            page = document.new_page()
            if text:
                page.insert_text((72, 72), text)
        if password:
            return document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=password)
        return document.tobytes()


@pytest.fixture
def pdf():
    return make_pdf("A first   page.", "", "A third page.")


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MAX_PDF_UPLOAD_BYTES", "10485760")
    monkeypatch.setenv("PDF_CHUNK_SIZE", "800")
    monkeypatch.setenv("PDF_CHUNK_OVERLAP", "100")
    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "embeddinggemma")

    def unexpected_request(request):
        pytest.fail(f"Unexpected Ollama request: {request.url.path}")

    client_class = httpx.AsyncClient

    def mock_ollama(handler):
        monkeypatch.setattr(
            httpx, "AsyncClient", partial(client_class, transport=httpx.MockTransport(handler))
        )

    mock_ollama(unexpected_request)
    repository = Mock(spec=DocumentRepository)
    repository.save_document.return_value = uuid4()
    monkeypatch.setitem(app.dependency_overrides, get_repository, lambda: repository)
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client, mock_ollama, repository


def installed_model():
    return httpx.Response(200, json={"models": [{"name": "embeddinggemma:latest"}]})


@pytest.mark.parametrize(("setting", "message"), [
    ("MAX_PDF_PAGES", "page limit"),
    ("MAX_PDF_TEXT_CHARS", "extracted text limit"),
    ("MAX_PDF_CHUNKS", "allowed number of chunks"),
])
def test_upload_rejects_expensive_pdfs_before_indexing(client, pdf, monkeypatch, setting, message):
    api, _, repository = client
    monkeypatch.setenv(setting, "1")
    response = api.post(UPLOAD, files={"file": ("sample.pdf", pdf)})
    assert response.status_code == 413
    assert message in response.json()["detail"]
    repository.save_document.assert_not_called()


def test_upload_treats_filename_as_display_metadata(client, pdf):
    api, mock_ollama, repository = client

    def ollama(request):
        if request.url.path == "/api/tags":
            return installed_model()
        return httpx.Response(200, json={"embeddings": [[1.0] * EMBEDDING_DIMENSION] * 2})

    mock_ollama(ollama)
    response = api.post(UPLOAD, files={"file": ("private-folder/display\u202ename.pdf", pdf)})
    assert response.status_code == 200
    assert response.json()["filename"] == "displayname.pdf"
    assert repository.save_document.call_args.kwargs["filename"] == "displayname.pdf"


def test_upload_rejects_excessive_part_metadata(client, pdf):
    api, _, repository = client
    response = api.post(UPLOAD, files={"file": ("a" * 8192 + ".pdf", pdf)})
    assert response.status_code == 400
    repository.save_document.assert_not_called()


def test_upload_pdf_and_embed_in_batches(client, monkeypatch):
    api, mock_ollama, repository = client
    monkeypatch.setenv("PDF_CHUNK_SIZE", "8")
    monkeypatch.setenv("PDF_CHUNK_OVERLAP", "2")
    calls = []

    def ollama(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/api/tags":
            return installed_model()
        body = json.loads(request.content)
        assert body["model"] == "embeddinggemma" and body["truncate"] is False
        expected = [["A first", "t page.", "A third", "d page."], ["Final."]]
        assert body["input"] == expected[len(calls) - 2]
        vectors = [[1, 0.5, -0.1] + [0] * (EMBEDDING_DIMENSION - 3) for _ in body["input"]]
        return httpx.Response(200, json={"embeddings": vectors})

    mock_ollama(ollama)
    pdf_bytes = make_pdf("A first   page.", "", "A third page.", "Final.")
    response = api.post(UPLOAD, files={"file": ("sample.dat", pdf_bytes, "application/octet-stream")})

    assert response.status_code == 200
    body = response.json()
    assert UUID(body.pop("document_id")) == repository.save_document.return_value
    assert body == {
        "filename": "sample.dat",
        "page_count": 4,
        "chunk_count": 5,
        "embedding_model": "embeddinggemma",
        "embedding_dimension": EMBEDDING_DIMENSION,
        "status": "processed",
    }
    assert calls == [("GET", "/api/tags"), ("POST", "/api/embed"), ("POST", "/api/embed")]
    saved = repository.save_document.call_args.kwargs
    assert [chunk.page_number for chunk in saved["chunks"]] == [1, 1, 3, 3, 4]
    assert len(saved["vectors"]) == len(saved["chunks"]) == 5


@pytest.mark.parametrize(
    ("contents", "status", "detail"),
    [
        (b"plain text", 415, "The upload is not a PDF."),
        (b"", 400, "The uploaded file is empty."),
        (b"%PDF-1.7\ncorrupted data", 400, "The PDF is damaged and could not be processed."),
    ],
)
def test_invalid_upload(client, contents, status, detail):
    api, _, _ = client
    response = api.post(UPLOAD, files={"file": ("sample.pdf", contents, "application/pdf")})
    assert response.status_code == status
    assert response.json() == {"detail": detail}


@pytest.mark.parametrize("body_size", [512, 70_000])
def test_oversized_upload(client, monkeypatch, body_size):
    api, _, _ = client
    monkeypatch.setenv("MAX_PDF_UPLOAD_BYTES", "256")
    response = api.post(UPLOAD, files={"file": ("large.pdf", b"x" * body_size)})
    assert response.status_code == 413


def test_upload_rejects_multiple_files(client, pdf):
    api, _, _ = client
    response = api.post(UPLOAD, files=[("file", ("one.pdf", pdf)), ("file", ("two.pdf", pdf))])
    assert response.status_code == 400


@pytest.mark.parametrize(
    ("text", "password", "detail"),
    [
        ("", None, "The PDF contains no extractable text."),
        ("Protected text", "test-password", "Password-protected PDFs cannot be read."),
    ],
)
def test_unreadable_pdf(client, text, password, detail):
    api, _, _ = client
    response = api.post(UPLOAD, files={"file": ("sample.pdf", make_pdf(text, password=password))})
    assert response.status_code == 400
    assert response.json() == {"detail": detail}


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (httpx.ConnectError, 503, "Ollama is unavailable."),
        (httpx.ReadTimeout, 504, "The Ollama embedding request timed out."),
    ],
)
def test_upload_handles_ollama_errors(client, pdf, error, status, detail):
    api, mock_ollama, _ = client

    def fail(request):
        if request.url.path == "/api/tags" and error is httpx.ReadTimeout:
            return installed_model()
        raise error("Private details", request=request)

    mock_ollama(fail)
    response = api.post(UPLOAD, files={"file": ("sample.pdf", pdf)})
    assert response.status_code == status
    assert response.json() == {"detail": detail}


def test_upload_checks_configured_embedding_model_before_generation(client, pdf, monkeypatch):
    api, mock_ollama, _ = client
    monkeypatch.setenv("OLLAMA_EMBEDDING_MODEL", "custom-model")

    def ollama(request):
        assert request.url.path == "/api/tags"
        return installed_model()

    mock_ollama(ollama)
    response = api.post(UPLOAD, files={"file": ("sample.pdf", pdf)})
    assert response.status_code == 503
    assert response.json() == {"detail": "The configured Ollama embedding model is not installed."}


@pytest.mark.parametrize(
    "vectors",
    [
        [[1] * EMBEDDING_DIMENSION],
        [[1] * EMBEDDING_DIMENSION, [2]],
        [[True] * EMBEDDING_DIMENSION, [2] * EMBEDDING_DIMENSION],
        [[float("inf")] * EMBEDDING_DIMENSION, [2] * EMBEDDING_DIMENSION],
        [[0] * EMBEDDING_DIMENSION, [2] * EMBEDDING_DIMENSION],
    ],
)
def test_upload_rejects_invalid_vectors(client, pdf, vectors):
    api, mock_ollama, repository = client

    def ollama(request):
        if request.url.path == "/api/tags":
            return installed_model()
        return httpx.Response(200, content=json.dumps({"embeddings": vectors}))

    mock_ollama(ollama)
    response = api.post(UPLOAD, files={"file": ("sample.pdf", pdf)})
    assert response.status_code == 502
    assert response.json() == {"detail": "Ollama could not generate valid embeddings."}
    repository.save_document.assert_not_called()


def test_upload_never_reports_success_when_database_fails(client, pdf):
    api, mock_ollama, repository = client
    repository.save_document.side_effect = OperationalError(
        "INSERT confidential", {}, RuntimeError("private connection details")
    )

    def ollama(request):
        if request.url.path == "/api/tags":
            return installed_model()
        return httpx.Response(200, json={"embeddings": [[1] * EMBEDDING_DIMENSION] * 2})

    mock_ollama(ollama)
    response = api.post(UPLOAD, files={"file": ("sample.pdf", pdf)})
    assert response.status_code == 503
    assert response.json() == {"detail": "The database is unavailable."}
    repository.save_document.assert_called_once()

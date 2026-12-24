from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.embeddings import EMBEDDING_DIMENSION, get_embedding_service
from app.main import app
from app.repository import DocumentRepository, get_repository


@pytest.fixture
def api(monkeypatch):
    repository = Mock(spec=DocumentRepository)
    service = SimpleNamespace(
        model="embeddinggemma", embed_texts=AsyncMock(return_value=[[1] * EMBEDDING_DIMENSION])
    )
    monkeypatch.setitem(app.dependency_overrides, get_repository, lambda: repository)
    monkeypatch.setitem(app.dependency_overrides, get_embedding_service, lambda: service)
    with TestClient(app, base_url="http://localhost") as client:
        yield client, repository, service


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"query": "  "},
        {"query": 42},
        {"query": "x" * 2001},
        {"query": "leave", "top_k": 0},
        {"query": "leave", "top_k": 51},
        {"query": "leave", "top_k": "5"},
        {"query": "leave", "document_id": "bad-id"},
    ],
)
def test_search_rejects_invalid_input(api, body):
    client, repository, service = api
    assert client.post("/api/search", json=body).status_code == 422
    repository.search.assert_not_called()
    service.embed_texts.assert_not_awaited()


def test_missing_document_returns_404(api):
    client, repository, service = api
    repository.get_document.return_value = None
    document_id = str(uuid4())
    assert client.get(f"/api/documents/{document_id}").status_code == 404
    response = client.post("/api/search", json={"query": "leave", "document_id": document_id})
    assert response.status_code == 404
    service.embed_texts.assert_not_awaited()


def test_database_failure_is_sanitized(api):
    client, repository, _ = api
    repository.list_documents.side_effect = OperationalError(
        "SELECT confidential", {}, RuntimeError("private connection details")
    )
    response = client.get("/api/documents")
    assert response.status_code == 503
    assert response.json() == {"detail": "The database is unavailable."}

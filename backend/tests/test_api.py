from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.ollama import (
    OllamaResponseError,
    OllamaService,
    OllamaTimeout,
    OllamaUnavailable,
    get_ollama_service,
)


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


@pytest.fixture
def ollama(monkeypatch):
    service = OllamaService("http://127.0.0.1:11434", "qwen2.5:1.5b", 180)
    monkeypatch.setattr(
        service, "generate", AsyncMock(return_value="AI enables machines to learn and reason.")
    )
    monkeypatch.setitem(app.dependency_overrides, get_ollama_service, lambda: service)
    return service


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/", {"message": "Welcome to DocuMind AI!"}),
        ("/api/health", {"status": "ok"}),
    ],
)
def test_existing_json_endpoints(client, path, body):
    response = client.get(path)
    assert response.status_code == 200
    assert response.json() == body


def test_docs_lists_chat(client):
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "Swagger UI" in docs.text
    schema = client.get("/openapi.json").json()
    assert "post" in schema["paths"]["/api/chat"]


def test_chat_success(client, ollama):
    response = client.post("/api/chat", json={"question": "  What is artificial intelligence?  "})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "AI enables machines to learn and reason.",
        "model": "qwen2.5:1.5b",
    }
    ollama.generate.assert_awaited_once_with("What is artificial intelligence?")


@pytest.mark.parametrize(
    "body", [{"question": ""}, {"question": " \t\n "}, {"question": 42}, {}]
)
def test_chat_rejects_invalid_questions(client, ollama, body):
    response = client.post("/api/chat", json=body)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "question"]
    ollama.generate.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "status_code", "detail"),
    [
        (OllamaUnavailable, 503, "Ollama is unavailable."),
        (OllamaTimeout, 504, "Ollama generation timed out."),
        (OllamaResponseError, 502, "Ollama could not generate an answer."),
    ],
)
def test_chat_handles_ollama_errors(client, ollama, error, status_code, detail):
    ollama.generate.side_effect = error("Internal exception details")

    response = client.post("/api/chat", json={"question": "Hello"})

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}

import asyncio
import json
from functools import partial

import httpx
import pytest

from app.ollama import (
    OllamaResponseError,
    OllamaTimeout,
    OllamaUnavailable,
    get_ollama_service,
)


@pytest.fixture
def mock_transport(monkeypatch):
    client_class = httpx.AsyncClient

    def install(handler):
        monkeypatch.setattr(
            httpx, "AsyncClient", partial(client_class, transport=httpx.MockTransport(handler))
        )

    return install


def test_generate_uses_configured_url_model_and_timeout(monkeypatch, mock_transport):
    monkeypatch.setenv("OLLAMA_URL", "http://localhost:12345/")
    monkeypatch.setenv("OLLAMA_MODEL", "custom-model")
    monkeypatch.setenv("OLLAMA_TIMEOUT_SECONDS", "90")

    def generate(request):
        assert request.method == "POST"
        assert str(request.url) == "http://localhost:12345/api/generate"
        assert json.loads(request.content) == {
            "model": "custom-model",
            "prompt": "Hello",
            "stream": False,
            "options": {"num_predict": 768},
        }
        assert request.extensions["timeout"]["read"] == 90.0
        return httpx.Response(200, json={"response": "Hello there!"})

    mock_transport(generate)

    assert asyncio.run(get_ollama_service().generate("Hello")) == "Hello there!"


def test_generate_sends_optional_system_prompt_and_output_schema(mock_transport):
    schema = {"type": "object", "properties": {"excerpts": {"type": "array"}}}
    options = {"temperature": 0, "num_predict": 400}

    def generate(request):
        body = json.loads(request.content)
        assert body["system"] == "Use only the supplied sources."
        assert body["format"] == schema
        assert body["options"] == options and body["stream"] is False
        return httpx.Response(200, json={"response": '{"excerpts":[]}'})

    mock_transport(generate)
    answer = asyncio.run(get_ollama_service().generate(
        "Question and sources",
        system="Use only the supplied sources.",
        output_schema=schema,
        options=options,
    ))
    assert answer == '{"excerpts":[]}'


@pytest.mark.parametrize(
    ("upstream_error", "service_error"),
    [
        (httpx.ConnectError, OllamaUnavailable),
        (httpx.ConnectTimeout, OllamaUnavailable),
        (httpx.ReadTimeout, OllamaTimeout),
    ],
)
def test_generate_handles_transport_errors(mock_transport, upstream_error, service_error):
    def fail(request):
        raise upstream_error("Network error", request=request)

    mock_transport(fail)

    with pytest.raises(service_error):
        asyncio.run(get_ollama_service().generate("Hello"))


@pytest.mark.parametrize("body", [b"invalid JSON", b"[]", b"{}", b'{"response":" "}', b'{"response":42}'])
def test_generate_rejects_malformed_responses(mock_transport, body):
    mock_transport(lambda request: httpx.Response(200, content=body))

    with pytest.raises(OllamaResponseError):
        asyncio.run(get_ollama_service().generate("Hello"))


@pytest.mark.parametrize("body", [
    b" " * (512 * 1024 + 1),
    json.dumps({"response": "x" * 16_001}).encode(),
])
def test_generate_rejects_excessive_model_data(mock_transport, body):
    mock_transport(lambda _: httpx.Response(200, content=body))
    with pytest.raises(OllamaResponseError):
        asyncio.run(get_ollama_service().generate("Hello"))


def test_ollama_requires_a_local_service(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "https://example.invalid")
    with pytest.raises(ValueError, match="local Ollama service"):
        get_ollama_service()


def test_ollama_explicitly_allows_only_docker_desktop_host(monkeypatch):
    monkeypatch.delenv("DOCUMIND_OLLAMA_DOCKER_HOST", raising=False)
    monkeypatch.setenv("OLLAMA_URL", "http://host.docker.internal:11434")
    with pytest.raises(ValueError, match="local Ollama service"):
        get_ollama_service()
    monkeypatch.setenv("DOCUMIND_OLLAMA_DOCKER_HOST", "1")
    assert get_ollama_service().base_url == "http://host.docker.internal:11434"
    monkeypatch.setenv("OLLAMA_URL", "http://example.invalid:11434")
    with pytest.raises(ValueError, match="local Ollama service"):
        get_ollama_service()


@pytest.mark.parametrize(
    ("status_code", "service_error"), [(404, OllamaResponseError), (503, OllamaUnavailable)]
)
def test_generate_handles_ollama_http_errors(mock_transport, status_code, service_error):
    mock_transport(lambda request: httpx.Response(status_code, json={"error": "Upstream failure"}))

    with pytest.raises(service_error):
        asyncio.run(get_ollama_service().generate("Hello"))

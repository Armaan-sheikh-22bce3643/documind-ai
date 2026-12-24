import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from uuid import UUID

from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from app.local_safety import LocalSafetyMiddleware
from app.main import app
from app.ollama import get_ollama_service


def test_restricts_host_and_browser_origin_without_cors():
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/health", headers={"Host": "example.invalid"}).status_code == 403
        assert client.get("/api/health", headers={"Origin": "https://example.invalid"}).status_code == 403
        assert client.get("/api/health", headers={"Origin": "null"}).status_code == 403
        allowed = client.get("/api/health", headers={"Origin": "http://127.0.0.1:5173"})
        assert allowed.status_code == 200
        assert "access-control-allow-origin" not in allowed.headers
        assert allowed.headers["cache-control"] == "no-store"
        assert allowed.headers["x-frame-options"] == "DENY"


def test_container_origin_and_host_lists_narrow_loopback_access(monkeypatch):
    monkeypatch.setenv("DOCUMIND_TRUSTED_HOSTS", "localhost:18092,127.0.0.1:8001")
    monkeypatch.setenv("DOCUMIND_TRUSTED_ORIGINS", "http://localhost:18092")

    async def health(scope, receive, send):
        if scope["type"] == "http":
            await JSONResponse({"status": "ok"})(scope, receive, send)

    client = TestClient(LocalSafetyMiddleware(health), base_url="http://localhost:18092")
    assert client.get("/api/health", headers={"Origin": "http://localhost:18092"}).status_code == 200
    assert client.get("/api/health", headers={"Origin": "http://localhost:18093"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "localhost:18093"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "127.0.0.1:8001"}).status_code == 200



def test_request_limits_and_validation_do_not_echo_content(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.documind")
    with TestClient(app, base_url="http://localhost") as client:
        oversized = client.post("/api/chat", content=b" " * 17000)
        assert oversized.status_code == 413
        secret_marker = "SYNTHETIC_PRIVATE_MARKER"
        invalid = client.post("/api/chat", json={"question": secret_marker * 120})
        assert invalid.status_code == 422
        assert secret_marker not in invalid.text
        request_id = invalid.headers["x-request-id"]
        assert UUID(request_id).hex == request_id
        bad_pagination = client.get("/api/workflows?offset=100001")
        assert bad_pagination.status_code == 422
    assert secret_marker not in caplog.text
    assert f"request id={request_id}" in caplog.text
    assert "route=/api/chat status=422 category=validation" in caplog.text


def test_unexpected_exception_is_redacted(monkeypatch, caplog):
    async def fail(question):
        raise RuntimeError("SYNTHETIC_INTERNAL_PRIVATE_ERROR")

    caplog.set_level(logging.INFO, logger="uvicorn.error.documind")
    monkeypatch.setitem(app.dependency_overrides, get_ollama_service, lambda: SimpleNamespace(generate=fail))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/chat", json={"question": "A synthetic question"})
    assert response.status_code == 500
    assert response.json() == {"detail": "The service could not complete the request."}
    assert "SYNTHETIC_INTERNAL_PRIVATE_ERROR" not in caplog.text
    assert "category=internal" in caplog.text


def test_processing_rejects_overlap_and_releases_slot(monkeypatch):
    started, release = Event(), Event()

    async def generate(question):
        started.set()
        for _ in range(500):
            if release.is_set():
                return "Synthetic response"
            await asyncio.sleep(0.01)
        raise TimeoutError

    monkeypatch.setitem(app.dependency_overrides, get_ollama_service, lambda: SimpleNamespace(generate=generate, model="local"))
    with TestClient(app, base_url="http://127.0.0.1") as client, ThreadPoolExecutor() as pool:
        pending = pool.submit(client.post, "/api/chat", json={"question": "First"})
        try:
            assert started.wait(4)
            busy = client.post("/api/rag/ask", json={"question": "Second"})
            assert busy.status_code == 503 and busy.headers["retry-after"] == "5"
            assert client.get("/api/health").status_code == 200
        finally:
            release.set()
        assert pending.result(timeout=5).status_code == 200
        assert client.post("/api/chat", json={"question": "Recovery"}).status_code == 200

"""Loopback development entry point for request-local RAG traces."""

import json
import os
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Request

from backend.app.main import app
from backend.app.embeddings import OllamaEmbeddingService, get_embedding_service
from backend.app.ollama import OllamaService, get_ollama_service
from backend.app.rag import RAGService
from backend.app.rag_api import get_rag_service
from backend.app.rag_trace import RAGTrace
from backend.app.repository import Repository


def trace_service(
    request: Request,
    repository: Repository,
    embeddings: Annotated[OllamaEmbeddingService, Depends(get_embedding_service)],
    generator: Annotated[OllamaService, Depends(get_ollama_service)],
) -> RAGService:
    service = get_rag_service(repository, embeddings, generator)
    if os.getenv("DOCUMIND_TRACE_PATH") and request.client and request.client.host in {"127.0.0.1", "::1"}:
        service.trace = RAGTrace(include_content=os.getenv("DOCUMIND_TRACE_SYNTHETIC_CONTENT") == "1")
        request.state.rag_trace = service.trace
    return service


def create_app():
    # The development entry point runs in a dedicated process.
    app.dependency_overrides[get_rag_service] = trace_service

    @app.middleware("http")
    async def save_trace(request: Request, call_next):
        try:
            return await call_next(request)
        finally:
            if trace := getattr(request.state, "rag_trace", None):
                destination = Path(os.environ["DOCUMIND_TRACE_PATH"])
                entry = {"case_id": request.headers.get("X-Evaluation-Case"), "events": trace.events}
                with destination.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

    return app

from asyncio import timeout
import os
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from .embeddings import OllamaEmbeddingService, get_embedding_service
from .ollama import OllamaService, get_ollama_service
from .rag import RAGAnswer, RAGGenerationError, RAGGenerationTimeout, RAGService
from .repository import Repository

router = APIRouter(prefix="/api/rag", tags=["rag"])


class RAGRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=2000)
    ]
    document_id: UUID | None = None
    top_k: Annotated[int, Field(strict=True, ge=1, le=10)] = 5


def get_rag_service(
    repository: Repository,
    embeddings: Annotated[OllamaEmbeddingService, Depends(get_embedding_service)],
    generator: Annotated[OllamaService, Depends(get_ollama_service)],
) -> RAGService:
    return RAGService(
        repository,
        embeddings,
        generator,
        min_similarity=float(os.getenv("RAG_MIN_SIMILARITY", "0.45")),
        max_context_chars=int(os.getenv("RAG_MAX_CONTEXT_CHARS", "4800")),
        profile=os.getenv("RAG_PROFILE", "baseline"),
    )


@router.post(
    "/ask",
    responses={
        404: {"description": "Document not found"},
        409: {"description": "Document uses a different embedding model"},
        502: {"description": "Ollama returned an invalid embedding or RAG response"},
        503: {"description": "Ollama, the embedding model, or the database is unavailable"},
        504: {"description": "Embedding or generation timed out"},
    },
)
async def ask(
    request: RAGRequest, service: Annotated[RAGService, Depends(get_rag_service)]
) -> RAGAnswer:
    try:
        async with timeout(600):
            return await service.ask(
                request.question, document_id=request.document_id, top_k=request.top_k
            )
    except TimeoutError:
        raise HTTPException(504, "The assistant reached its processing time limit.") from None
    except RAGGenerationTimeout:
        raise HTTPException(504, "Ollama generation timed out.") from None
    except RAGGenerationError:
        raise HTTPException(502, "Ollama returned an invalid RAG response.") from None

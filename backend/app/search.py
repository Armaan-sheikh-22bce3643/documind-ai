from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints

from .embeddings import OllamaEmbeddingService, get_embedding_service
from .repository import Repository
from .retrieval import retrieve_chunks

router = APIRouter(prefix="/api", tags=["search"])


class SearchRequest(BaseModel):
    query: Annotated[
        str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=2000)
    ]
    top_k: Annotated[int, Field(strict=True, ge=1, le=50)] = 5
    document_id: UUID | None = None


class SearchResult(BaseModel):
    document_id: UUID
    filename: str
    page_number: int
    content: str
    similarity_score: float


@router.post(
    "/search",
    responses={
        404: {"description": "Document not found"},
        409: {"description": "Document uses a different embedding model"},
        502: {"description": "Ollama returned an invalid embedding"},
        503: {"description": "Ollama, the embedding model, or the database is unavailable"},
        504: {"description": "Ollama request timed out"},
    },
)
async def search(
    request: SearchRequest,
    embeddings: Annotated[OllamaEmbeddingService, Depends(get_embedding_service)],
    repository: Repository,
) -> list[SearchResult]:
    results = await retrieve_chunks(
        request.query,
        top_k=request.top_k,
        document_id=request.document_id,
        embeddings=embeddings,
        repository=repository,
    )
    return [SearchResult.model_validate(row) for row in results]

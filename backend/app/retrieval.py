from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.engine import RowMapping
from starlette.concurrency import run_in_threadpool

from .embeddings import OllamaEmbeddingService, model_aliases
from .repository import DocumentRepository


class DocumentNotFound(Exception):
    pass


class EmbeddingModelMismatch(Exception):
    pass


async def retrieve_chunks(
    query: str,
    *,
    top_k: int,
    document_id: UUID | None,
    embeddings: OllamaEmbeddingService,
    repository: DocumentRepository,
) -> Sequence[RowMapping]:
    models = model_aliases(embeddings.model)
    if document_id is not None:
        document = await run_in_threadpool(repository.get_document, document_id)
        if document is None:
            raise DocumentNotFound
        if document["embedding_model"] not in models:
            raise EmbeddingModelMismatch

    [vector] = await embeddings.embed_texts([query])
    return await run_in_threadpool(
        repository.search,
        vector=vector,
        embedding_models=models,
        top_k=top_k,
        document_id=document_id,
    )

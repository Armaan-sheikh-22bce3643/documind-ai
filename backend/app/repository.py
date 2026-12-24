import json
from collections.abc import Sequence
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, Request
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Engine, RowMapping

from .chunking import TextChunk

DOCUMENT_FIELDS = "id AS document_id, filename, page_count, chunk_count, embedding_model, created_at"


class DocumentRepository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def save_document(
        self,
        *,
        filename: str,
        page_count: int,
        embedding_model: str,
        chunks: Sequence[TextChunk],
        vectors: Sequence[list[float]],
    ) -> UUID:
        document_id = uuid4()
        with self.engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO documents (id, filename, page_count, chunk_count, embedding_model)
                    VALUES (:id, :filename, :page_count, :chunk_count, :embedding_model)
                """),
                {
                    "id": document_id,
                    "filename": filename,
                    "page_count": page_count,
                    "chunk_count": len(chunks),
                    "embedding_model": embedding_model,
                },
            )
            connection.execute(
                text("""
                    INSERT INTO document_chunks (id, document_id, page_number, chunk_index, content, embedding)
                    VALUES (:id, :document_id, :page_number, :chunk_index, :content, CAST(:embedding AS vector))
                """),
                [
                    {
                        "id": uuid4(),
                        "document_id": document_id,
                        "page_number": chunk.page_number,
                        "chunk_index": index,
                        "content": chunk.text,
                        "embedding": json.dumps(vector, allow_nan=False, separators=(",", ":")),
                    }
                    for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
                ],
            )
        return document_id

    def list_documents(self) -> Sequence[RowMapping]:
        with self.engine.connect() as connection:
            return connection.execute(
                text(f"SELECT {DOCUMENT_FIELDS} FROM documents ORDER BY created_at DESC, id DESC")
            ).mappings().all()

    def library_stats(self) -> RowMapping:
        with self.engine.connect() as connection:
            return connection.execute(text("""
                SELECT (SELECT count(*) FROM documents) AS document_count,
                       count(DISTINCT (document_id, page_number)) AS indexed_page_count,
                       count(*) AS indexed_chunk_count
                FROM document_chunks
            """)).mappings().one()

    def get_document(self, document_id: UUID) -> RowMapping | None:
        with self.engine.connect() as connection:
            return connection.execute(
                text(f"SELECT {DOCUMENT_FIELDS} FROM documents WHERE id = :document_id"),
                {"document_id": document_id},
            ).mappings().one_or_none()

    def read_passages(
        self, document_id: UUID, *, limit: int, priorities: tuple[int, ...]
    ) -> Sequence[RowMapping]:
        with self.engine.connect() as connection:
            return connection.execute(
                text("""
                    SELECT id AS chunk_id, document_id, page_number, chunk_index, content
                    FROM document_chunks WHERE document_id = :document_id
                    ORDER BY (chunk_index = ANY(CAST(:priorities AS integer[]))) DESC, chunk_index
                    LIMIT :limit
                """),
                {"document_id": document_id, "limit": limit, "priorities": list(priorities)},
            ).mappings().all()

    def search(
        self,
        *,
        vector: list[float],
        embedding_models: tuple[str, ...],
        top_k: int,
        document_id: UUID | None,
    ) -> Sequence[RowMapping]:
        document_filter = "AND c.document_id = :document_id" if document_id is not None else ""
        query = text(f"""
            SELECT d.id AS document_id, d.filename, c.page_number, c.chunk_index, c.content,
                   1 - (c.embedding <=> CAST(:embedding AS vector)) AS similarity_score
            FROM document_chunks AS c
            JOIN documents AS d ON d.id = c.document_id
            WHERE d.embedding_model IN :models {document_filter}
            ORDER BY similarity_score DESC, c.document_id, c.chunk_index
            LIMIT :top_k
        """).bindparams(bindparam("models", expanding=True))
        with self.engine.connect() as connection:
            return connection.execute(
                query,
                {
                    "embedding": json.dumps(vector, allow_nan=False, separators=(",", ":")),
                    "models": embedding_models,
                    "top_k": top_k,
                    "document_id": document_id,
                },
            ).mappings().all()


def get_repository(request: Request) -> DocumentRepository:
    return DocumentRepository(request.app.state.database_engine)


Repository = Annotated[DocumentRepository, Depends(get_repository)]

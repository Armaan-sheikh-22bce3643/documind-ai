from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from .chat import router as chat_router
from .database import create_database_engine
from .documents import router as documents_router
from .embeddings import EmbeddingModelMissing
from .local_safety import LocalSafetyMiddleware
from .ollama import OllamaResponseError, OllamaTimeout, OllamaUnavailable
from .rag_api import router as rag_router
from .retrieval import DocumentNotFound, EmbeddingModelMismatch
from .search import router as search_router
from .workflow_api import router as workflow_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = create_database_engine()
    app.state.database_engine = engine
    try:
        yield
    finally:
        await run_in_threadpool(engine.dispose)


app = FastAPI(title="DocuMind AI", lifespan=lifespan)
app.add_middleware(LocalSafetyMiddleware)
app.include_router(chat_router)
app.include_router(documents_router)
app.include_router(search_router)
app.include_router(rag_router)
app.include_router(workflow_router)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    known = {
        "body", "path", "query", "question", "top_k", "document_id", "document_a_id",
        "document_b_id", "operations", "workflow_id", "limit", "offset", "format",
    }
    detail = [
        {"loc": [part for part in error["loc"] if isinstance(part, int) or part in known],
         "msg": "Invalid request value.", "type": error["type"]}
        for error in exc.errors()[:20]
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(DocumentNotFound)
async def missing_document(request: Request, exc: DocumentNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "Document not found."})


@app.exception_handler(EmbeddingModelMismatch)
async def embedding_model_mismatch(request: Request, exc: EmbeddingModelMismatch) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "The document uses a different embedding model."})


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    request.state.error_category = "database_unavailable"
    return JSONResponse(status_code=503, content={"detail": "The database is unavailable."})


@app.exception_handler(OllamaUnavailable)
@app.exception_handler(OllamaTimeout)
@app.exception_handler(OllamaResponseError)
async def embedding_error(request: Request, exc: Exception) -> JSONResponse:
    if isinstance(exc, EmbeddingModelMissing):
        request.state.error_category = "embedding_model_missing"
        status, detail = 503, "The configured Ollama embedding model is not installed."
    elif isinstance(exc, OllamaUnavailable):
        request.state.error_category = "ollama_unavailable"
        status, detail = 503, "Ollama is unavailable."
    elif isinstance(exc, OllamaTimeout):
        request.state.error_category = "ollama_timeout"
        status, detail = 504, "The Ollama embedding request timed out."
    else:
        status, detail = 502, "Ollama could not generate valid embeddings."
    return JSONResponse(status_code=status, content={"detail": detail})


@app.get("/")
async def read_root() -> dict[str, str]:
    return {"message": "Welcome to DocuMind AI!"}


@app.get("/api/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}

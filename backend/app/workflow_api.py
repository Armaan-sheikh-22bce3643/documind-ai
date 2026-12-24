import os
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from .analysis_models import AnalysisLimits, AnalysisRecord, AnalyzeRequest, WorkflowResponse
from .embeddings import OllamaEmbeddingService, get_embedding_service
from .local_safety import logger
from .ollama import OllamaService, get_ollama_service
from .repository import Repository
from .workflow_models import CompareRequest, WorkflowRecord
from .workflow_reports import (
    MEDIA_TYPES, ReportFormat, ReportRenderError, ReportSizeExceeded, ReportUnavailable, generate_workflow_report,
)
from .workflow_store import WorkflowStore
from .workflow_tools import WorkflowTools
from .workflows import WorkflowRunner

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


def get_workflow_store(request: Request) -> WorkflowStore:
    return WorkflowStore(request.app.state.database_engine)


Store = Annotated[WorkflowStore, Depends(get_workflow_store)]


def get_analysis_limits() -> AnalysisLimits:
    return AnalysisLimits(
        steps=os.getenv("ANALYSIS_MAX_STEPS", "5"),
        context_chars=os.getenv("ANALYSIS_MAX_CONTEXT_CHARS", "3200"),
        timeout_seconds=os.getenv("ANALYSIS_TIMEOUT_SECONDS", "100"),
        model_timeout_seconds=os.getenv("ANALYSIS_MODEL_TIMEOUT_SECONDS", "20"),
    )


def _log_workflow(request: Request, record: WorkflowResponse) -> None:
    logger.info("workflow request_id=%s workflow_id=%s type=%s status=%s category=%s duration_ms=%s",
                request.state.request_id, record.workflow_id, record.workflow_type, record.status,
                record.error.code if record.error else "ok", record.duration_ms)


@router.post(
    "/analyze", status_code=201,
    responses={
        404: {"description": "Document not found"},
        503: {"description": "Workflow service busy or database unavailable"},
        504: {"description": "Document validation timed out"},
    },
)
async def analyze(
    body: AnalyzeRequest, request: Request, repository: Repository, store: Store,
    embeddings: Annotated[OllamaEmbeddingService, Depends(get_embedding_service)],
    generator: Annotated[OllamaService, Depends(get_ollama_service)],
    limits: Annotated[AnalysisLimits, Depends(get_analysis_limits)],
) -> AnalysisRecord:
    tools = WorkflowTools(repository, embeddings, generator, frozenset({body.document_id}))
    try:
        record = await WorkflowRunner(store, tools).analyze(body, limits)
    except TimeoutError:
        raise HTTPException(504, "Document validation timed out.") from None
    _log_workflow(request, record)
    return record


@router.post(
    "/compare", status_code=201,
    responses={
        404: {"description": "A selected document does not exist"},
        503: {"description": "Comparison service busy or database unavailable"},
        504: {"description": "Document validation timed out before a workflow could be created"},
    },
)
async def compare(
    body: CompareRequest, request: Request, repository: Repository, store: Store,
    embeddings: Annotated[OllamaEmbeddingService, Depends(get_embedding_service)],
    generator: Annotated[OllamaService, Depends(get_ollama_service)],
) -> WorkflowRecord:
    tools = WorkflowTools(repository, embeddings, generator, frozenset({body.document_a_id, body.document_b_id}))
    try:
        record = await WorkflowRunner(store, tools).compare(body)
    except TimeoutError:
        raise HTTPException(504, "Document validation timed out.") from None
    _log_workflow(request, record)
    return record


@router.get("")
def list_workflows(
    store: Store, limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> list[WorkflowResponse]:
    return list(store.list(limit, offset))


@router.get(
    "/{workflow_id}/export", response_class=Response,
    responses={
        200: {
            "description": "Download the persisted workflow report",
            "content": {media_type.split(";")[0]: {"schema": {"type": "string", "format": "binary"}}
                        for media_type in MEDIA_TYPES.values()},
        },
        404: {"description": "Workflow not found"},
        409: {"description": "Workflow has no exportable result"},
        500: {"description": "Report rendering failed"},
        503: {"description": "Database unavailable"},
    },
)
def export_workflow(
    workflow_id: UUID, store: Store,
    format: Annotated[ReportFormat, Query(description="Report file format")],
) -> Response:
    record = store.get(workflow_id)
    if record is None:
        raise HTTPException(404, "Workflow not found.")
    try:
        content = generate_workflow_report(record, format)
    except ReportUnavailable:
        raise HTTPException(409, "The workflow has no exportable result.") from None
    except ReportSizeExceeded:
        raise HTTPException(409, "The saved result exceeds the report size limit.") from None
    except ReportRenderError:
        raise HTTPException(500, "The report could not be rendered.") from None
    filename = f"documind-{record.workflow_type}-{workflow_id}.{format.value}"
    return Response(content, media_type=MEDIA_TYPES[format], headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/{workflow_id}", responses={404: {"description": "Workflow not found"}})
def get_workflow(workflow_id: UUID, store: Store) -> WorkflowResponse:
    record = store.get(workflow_id)
    if record is None:
        raise HTTPException(404, "Workflow not found.")
    return record

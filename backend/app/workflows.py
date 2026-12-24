from asyncio import CancelledError, timeout
from inspect import isawaitable
from time import perf_counter
from uuid import UUID

from anyio import CancelScope
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from .analysis_models import AnalysisLimits, AnalyzeRequest, WorkflowResponse
from .analysis_tools import AnalysisTools, verify_analysis
from .ollama import OllamaResponseError, OllamaTimeout, OllamaUnavailable
from .workflow_compare import compare_facts, verify_citations
from .workflow_models import (
    CompareInputs, CompareRequest, DocumentToolInput, MAX_CHUNKS, Operation, ReadInput, RetrieveInput,
    Step, VerificationInput, WORKFLOW_TIMEOUT, WorkflowError,
)
from .workflow_store import WorkflowStore
from .workflow_tools import ToolRequestError, WorkflowTools

MAX_STEPS = 7
RETRIEVAL_QUERY = "Policy clauses, eligibility, entitlements, limits, deadlines, requirements, and exceptions."


class WorkflowLimit(Exception):
    pass


def workflow_error(exc: Exception) -> WorkflowError:
    if isinstance(exc, (TimeoutError, OllamaTimeout)):
        return WorkflowError(code="timeout", message="The workflow or a model request reached its time limit.")
    if isinstance(exc, OllamaUnavailable):
        return WorkflowError(code="model_unavailable", message="The configured local model is unavailable.")
    if isinstance(exc, OllamaResponseError):
        return WorkflowError(code="model_response_invalid", message="The local model returned invalid workflow data.")
    if isinstance(exc, SQLAlchemyError):
        return WorkflowError(code="database_unavailable", message="The workflow could not read or save database data.")
    if isinstance(exc, WorkflowLimit):
        return WorkflowError(code="execution_limit", message="The workflow reached its execution limit.")
    if isinstance(exc, ToolRequestError):
        return WorkflowError(code="invalid_tool_request", message="A workflow tool request failed validation.")
    return WorkflowError(code="workflow_failed", message="The workflow could not be completed.")


class WorkflowRunner:
    def __init__(self, store: WorkflowStore, tools: WorkflowTools) -> None:
        self.store = store
        self.tools = tools
        self.workflow_id: UUID | None = None
        self.steps_started = 0
        self.max_steps = MAX_STEPS
        self.active: tuple | None = None
        self.operations = {
            Operation.METADATA: self._metadata,
            Operation.RETRIEVE: self._retrieve,
            Operation.READ: self._read,
            Operation.EXTRACT: tools.extract,
            Operation.COMPARE: compare_facts,
            Operation.VERIFY: verify_citations,
        }

    async def _metadata(self, pair):
        if isinstance(pair, AnalyzeRequest):
            return (await self.tools.metadata(DocumentToolInput(document_id=pair.document_id)),)
        a = await self.tools.metadata(DocumentToolInput(document_id=pair.document_a_id))
        b = await self.tools.metadata(DocumentToolInput(document_id=pair.document_b_id))
        return a, b

    async def _retrieve(self, documents):
        priorities = {}
        for document in documents:
            if document.chunk_count > MAX_CHUNKS:
                request = RetrieveInput(document_id=document.document_id, query=RETRIEVAL_QUERY)
                priorities[document.document_id] = await self.tools.retrieve(request)
        return priorities

    async def _read(self, documents, priorities):
        results = []
        for document in documents:
            retrieved = priorities.get(document.document_id)
            request = ReadInput(document_id=document.document_id, priorities=retrieved.chunk_indices if retrieved else ())
            results.append(await self.tools.read(request, document))
        return results

    async def _save_step(self, error: WorkflowError | None = None) -> None:
        if self.workflow_id is None or self.active is None:
            return
        operation, side, started = self.active
        self.active = None
        step = Step(
            operation=operation, side=side, status="failed" if error else "completed",
            duration_ms=round((perf_counter() - started) * 1000), error=error,
        )
        saved = await run_in_threadpool(self.store.checkpoint, self.workflow_id, step)
        if not saved and error is None:
            raise WorkflowLimit

    async def step(self, operation: Operation, *args, side=None):
        if not isinstance(operation, Operation) or operation not in self.operations:
            raise ToolRequestError("Unsupported workflow operation.")
        if self.steps_started >= self.max_steps:
            raise WorkflowLimit
        self.steps_started += 1
        self.active = (operation, side, perf_counter())
        value = self.operations[operation](*args)
        if isawaitable(value):
            value = await value
        # Metadata is saved after the selected documents have been checked.
        if operation != Operation.METADATA:
            await self._save_step()
        return value

    async def compare(self, pair: CompareRequest) -> WorkflowResponse:
        return await self._execute(pair, self._compare_documents, WORKFLOW_TIMEOUT)

    async def analyze(self, request: AnalyzeRequest, limits: AnalysisLimits) -> WorkflowResponse:
        self.max_steps = limits.steps
        analyzer = AnalysisTools(self.tools.generator, limits, request)
        self.operations.update({Operation.ANALYZE: analyzer.extract, Operation.VERIFY_ANALYSIS: verify_analysis})
        return await self._execute(request, self._analyze_document, limits.timeout_seconds)

    async def _compare_documents(self, documents):
        priorities = {}
        if any(document.chunk_count > MAX_CHUNKS for document in documents):
            priorities = await self.step(Operation.RETRIEVE, documents)
        a, b = await self.step(Operation.READ, documents, priorities)
        a_facts = await self.step(Operation.EXTRACT, a, side="a")
        b_facts = await self.step(Operation.EXTRACT, b, side="b")
        comparison = await self.step(Operation.COMPARE, CompareInputs(document_a=a_facts, document_b=b_facts))
        if any(item.ordered_fallback for item in priorities.values()):
            comparison = comparison.model_copy(update={"limitations": (
                *comparison.limitations,
                "A document with an incompatible embedding model was sampled in stored order.",
            )})
        return await self.step(Operation.VERIFY, VerificationInput(
            comparison=comparison, document_a=a, document_b=b,
        ))

    async def _analyze_document(self, documents):
        # Ordered coverage prevents retrieval ranking from favoring one operation.
        read, = await self.step(Operation.READ, documents, {})
        extracted = await self.step(Operation.ANALYZE, read)
        return await self.step(Operation.VERIFY_ANALYSIS, extracted, read)

    async def _execute(self, request, plan, timeout_seconds: float) -> WorkflowResponse:
        try:
            async with timeout(timeout_seconds):
                documents = await self.step(Operation.METADATA, request)
                created = await run_in_threadpool(self.store.create, request)
                self.workflow_id = created.workflow_id
                await self._save_step()
                result = await plan(documents)
        except CancelledError:
            if self.workflow_id is not None:
                error = WorkflowError(code="cancelled", message="The workflow request was cancelled.")
                with CancelScope(shield=True):
                    await self._save_step(error)
                    await run_in_threadpool(self.store.finish, self.workflow_id, error=error)
            raise
        except Exception as exc:
            if self.workflow_id is None:
                raise
            error = workflow_error(exc)
            await self._save_step(error)
            return await run_in_threadpool(self.store.finish, self.workflow_id, error=error)
        return await run_in_threadpool(self.store.finish, self.workflow_id, result=result)

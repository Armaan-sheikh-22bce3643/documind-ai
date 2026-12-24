import json
from collections.abc import Sequence
from contextlib import contextmanager
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from .analysis_models import AnalysisRecord, AnalysisResult, AnalyzeRequest, WorkflowResponse
from .workflow_models import CompareRequest, ComparisonResult, Step, WorkflowError, WorkflowRecord, WORKFLOW_LEASE

FIELDS = """
    workflow_id, workflow_type, document_a_id, document_b_id, document_id, operations, status,
    created_at, completed_at, duration_ms, steps, result, error
"""


def parse_record(row) -> WorkflowResponse:
    values = dict(row)
    if values["workflow_type"] == "analyze":
        del values["document_a_id"], values["document_b_id"]
        return AnalysisRecord.model_validate(values)
    del values["document_id"], values["operations"]
    return WorkflowRecord.model_validate(values)
EXPIRE = """
    UPDATE workflow_executions SET status = 'interrupted', completed_at = expires_at,
        duration_ms = CAST(EXTRACT(EPOCH FROM (expires_at - created_at)) * 1000 AS INTEGER),
        error = '{"code":"interrupted","message":"The workflow stopped before it could record a result."}'::jsonb
    WHERE status = 'running' AND expires_at <= clock_timestamp()
"""


class WorkflowStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @contextmanager
    def _transaction(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            yield connection

    def create(self, request: CompareRequest | AnalyzeRequest) -> WorkflowResponse:
        analysis = isinstance(request, AnalyzeRequest)
        with self._transaction() as connection:
            row = connection.execute(text(f"""
                INSERT INTO workflow_executions (
                    workflow_id, workflow_type, document_a_id, document_b_id, document_id, operations, status, expires_at
                )
                VALUES (:id, :kind, :a, :b, :document, CAST(:operations AS jsonb), 'running',
                    clock_timestamp() + :lease * INTERVAL '1 second')
                RETURNING {FIELDS}
            """), {
                "id": uuid4(), "kind": "analyze" if analysis else "compare",
                "a": None if analysis else request.document_a_id,
                "b": None if analysis else request.document_b_id,
                "document": request.document_id if analysis else None,
                "operations": json.dumps(request.operations if analysis else ()), "lease": WORKFLOW_LEASE,
            }).mappings().one()
            return parse_record(row)

    def checkpoint(self, workflow_id: UUID, step: Step) -> bool:
        with self._transaction() as connection:
            result = connection.execute(text("""
                UPDATE workflow_executions
                SET steps = steps || CAST(:step AS jsonb)
                WHERE workflow_id = :id AND status = 'running' AND expires_at > clock_timestamp()
            """), {"id": workflow_id, "step": json.dumps([step.model_dump(mode="json")])})
            return result.rowcount == 1

    def finish(
        self,
        workflow_id: UUID,
        *,
        result: ComparisonResult | AnalysisResult | None = None,
        error: WorkflowError | None = None,
    ) -> WorkflowResponse:
        if (result is None) == (error is None):
            raise ValueError("Supply exactly one workflow outcome.")
        with self._transaction() as connection:
            row = connection.execute(text(f"""
                UPDATE workflow_executions SET status = :status, completed_at = clock_timestamp(),
                    duration_ms = CAST(EXTRACT(EPOCH FROM (clock_timestamp() - created_at)) * 1000 AS INTEGER),
                    result = CAST(:result AS jsonb), error = CAST(:error AS jsonb)
                WHERE workflow_id = :id AND status = 'running' AND expires_at > clock_timestamp()
                RETURNING {FIELDS}
            """), {
                "id": workflow_id, "status": "partial" if isinstance(result, AnalysisResult) and result.partial
                else "completed" if result is not None else "failed",
                "result": result.model_dump_json() if result is not None else None,
                "error": error.model_dump_json() if error is not None else None,
            }).mappings().one_or_none()
            if row is None:
                connection.execute(text(f"{EXPIRE} AND workflow_id = :id"), {"id": workflow_id})
                row = connection.execute(text(f"""
                    SELECT {FIELDS} FROM workflow_executions WHERE workflow_id = :id
                """), {"id": workflow_id}).mappings().one()
            return parse_record(row)

    def get(self, workflow_id: UUID) -> WorkflowResponse | None:
        with self._transaction() as connection:
            connection.execute(text(f"{EXPIRE} AND workflow_id = :id"), {"id": workflow_id})
            row = connection.execute(text(f"""
                SELECT {FIELDS} FROM workflow_executions WHERE workflow_id = :id
            """), {"id": workflow_id}).mappings().one_or_none()
            return parse_record(row) if row else None

    def list(self, limit: int, offset: int) -> Sequence[WorkflowResponse]:
        with self._transaction() as connection:
            connection.execute(text(EXPIRE))
            rows = connection.execute(text(f"""
                SELECT {FIELDS} FROM workflow_executions
                ORDER BY created_at DESC, workflow_id DESC LIMIT :limit OFFSET :offset
            """), {"limit": limit, "offset": offset}).mappings()
            return [parse_record(row) for row in rows]

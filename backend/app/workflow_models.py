from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_CHUNKS = 12
MAX_DOCUMENT_CHARS = 6400
MAX_MODEL_CONTEXT = 3200
MAX_MODEL_BATCHES = 3
WORKFLOW_TIMEOUT = 100
WORKFLOW_LEASE = 115


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CompareRequest(Schema):
    document_a_id: UUID
    document_b_id: UUID

    @model_validator(mode="after")
    def distinct_documents(self) -> Self:
        if self.document_a_id == self.document_b_id:
            raise ValueError("Choose two different documents.")
        return self


class DocumentReference(Schema):
    document_id: UUID
    filename: str
    page_count: int
    chunk_count: int


class DocumentToolInput(Schema):
    document_id: UUID


class RetrieveInput(DocumentToolInput):
    query: Annotated[str, Field(min_length=1, max_length=240)]
    limit: Annotated[int, Field(strict=True, ge=1, le=MAX_CHUNKS)] = 5


class RetrievedChunks(Schema):
    chunk_indices: Annotated[tuple[int, ...], Field(max_length=MAX_CHUNKS)]
    ordered_fallback: bool = False


class ReadInput(DocumentToolInput):
    priorities: Annotated[tuple[Annotated[int, Field(strict=True, ge=0)], ...], Field(max_length=MAX_CHUNKS)] = ()


class StoredPassage(Schema):
    chunk_id: UUID
    document_id: UUID
    page_number: int
    chunk_index: int
    content: str


class Coverage(Schema):
    document: DocumentReference
    inspected_chunks: int
    inspected_pages: tuple[int, ...]
    complete: bool
    structured_sections_complete: bool = False


class ReadResult(Schema):
    passages: Annotated[tuple[StoredPassage, ...], Field(max_length=MAX_CHUNKS)]
    coverage: Coverage


class Evidence(Schema):
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int
    quote: str


class Fact(Schema):
    topic: str
    passage: str
    evidence: Evidence
    explicit_heading: bool
    literal_numeric_clause: bool = False


class ExtractionResult(Schema):
    facts: tuple[Fact, ...]
    coverage: Coverage
    rejected_candidates: int = 0
    skipped_model_batches: int = 0
    model_requests: int = 0


class CompareInputs(Schema):
    document_a: ExtractionResult
    document_b: ExtractionResult


class Finding(Schema):
    finding_type: Literal["changed", "added", "removed", "possible_contradiction", "unmatched"]
    topic: str
    document_a_passage: str | None
    document_b_passage: str | None
    explanation: str
    document_a_citations: tuple[Evidence, ...] = ()
    document_b_citations: tuple[Evidence, ...] = ()
    verification_status: Literal["verified", "uncertain"]

    @model_validator(mode="after")
    def cited_sides_match_kind(self) -> Self:
        has_a = self.document_a_passage is not None
        has_b = self.document_b_passage is not None
        required = {
            "added": (False, True), "removed": (True, False),
            "changed": (True, True), "possible_contradiction": (True, True),
        }
        if self.finding_type == "unmatched":
            valid = has_a != has_b
        else:
            valid = (has_a, has_b) == required[self.finding_type]
        if not valid or (has_a != bool(self.document_a_citations)) or (has_b != bool(self.document_b_citations)):
            raise ValueError("A comparison finding must supply citations for its applicable sides.")
        return self


class ComparisonResult(Schema):
    document_a: Coverage
    document_b: Coverage
    findings: tuple[Finding, ...]
    limitations: tuple[str, ...] = ()
    model_requests: int = 0


class VerificationInput(Schema):
    comparison: ComparisonResult
    document_a: ReadResult
    document_b: ReadResult


class Operation(StrEnum):
    METADATA = "document_metadata"
    RETRIEVE = "retrieve_chunks"
    READ = "read_passages"
    EXTRACT = "extract_facts"
    COMPARE = "compare_facts"
    VERIFY = "verify_citations"
    ANALYZE = "extract_analysis_findings"
    VERIFY_ANALYSIS = "verify_analysis_findings"


class WorkflowError(Schema):
    code: str
    message: str


class Step(Schema):
    operation: Operation
    side: Literal["a", "b"] | None = None
    status: Literal["completed", "failed"]
    duration_ms: int
    error: WorkflowError | None = None


class WorkflowExecution(Schema):
    workflow_id: UUID
    created_at: datetime
    completed_at: datetime | None
    duration_ms: int | None
    steps: tuple[Step, ...]
    error: WorkflowError | None


class WorkflowRecord(WorkflowExecution):
    workflow_type: Literal["compare"]
    document_a_id: UUID
    document_b_id: UUID
    status: Literal["running", "completed", "failed", "interrupted"]
    result: ComparisonResult | None

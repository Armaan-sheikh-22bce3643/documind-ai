from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from .workflow_models import Coverage, Evidence, Schema, WorkflowExecution, WorkflowRecord


class AnalysisOperation(StrEnum):
    OBLIGATIONS = "obligations"
    DEADLINES = "deadlines"
    FINANCIAL = "financial_requirements"
    RISKS = "risk_indicators"
    RESPONSIBILITIES = "responsibilities"


class AnalyzeRequest(Schema):
    document_id: UUID
    operations: Annotated[tuple[AnalysisOperation, ...], Field(min_length=1, max_length=5)]

    @model_validator(mode="after")
    def unique_operations(self) -> Self:
        if len(self.operations) != len(set(self.operations)):
            raise ValueError("Select each analysis operation once.")
        return self


class AnalysisLimits(Schema):
    steps: Annotated[int, Field(ge=1, le=7)] = 5
    context_chars: Annotated[int, Field(ge=512, le=4800)] = 3200
    timeout_seconds: Annotated[float, Field(gt=0, le=100)] = 100
    model_timeout_seconds: Annotated[float, Field(gt=0, le=25)] = 20


class ExtractedFinding(Schema):
    title: str
    description: str
    evidence: Annotated[tuple[Evidence, ...], Field(min_length=1, max_length=2)]
    verification_status: Literal["verified", "needs_review"]


class ObligationFields(ExtractedFinding):
    responsible_party: str | None = None
    required_action: str
    deliverable: str | None = None
    conditions: str | None = None
    dependency: str | None = None
    completion_requirement: str | None = None


class Obligation(ObligationFields):
    operation: Literal["obligations"] = "obligations"


class Responsibility(ObligationFields):
    operation: Literal["responsibilities"] = "responsibilities"
    responsible_party: str


class Deadline(ExtractedFinding):
    operation: Literal["deadlines"] = "deadlines"
    kind: Literal["explicit_date", "relative_duration", "recurring", "unresolved"]
    deadline_text: str
    reference_text: str | None = None
    calendar_date: date | None = None


class FinancialRequirement(ExtractedFinding):
    operation: Literal["financial_requirements"] = "financial_requirements"
    kind: Literal["contract_value", "payment_term", "reimbursement_limit", "penalty", "fee", "financial_threshold"]
    amount_text: str | None = None
    conditions: str | None = None


class RiskIndicator(ExtractedFinding):
    operation: Literal["risk_indicators"] = "risk_indicators"
    category: Literal[
        "explicit_penalty", "conflicting_requirements", "ambiguous_deadline", "unclear_responsibility",
        "conditional_payment", "explicit_liability", "inconsistent_values",
    ]
    basis: Literal["stated_term", "interpretation"]


AnalysisFinding = Annotated[
    Obligation | Responsibility | Deadline | FinancialRequirement | RiskIndicator,
    Field(discriminator="operation"),
]


class AnalysisResult(Schema):
    coverage: Coverage
    findings: tuple[AnalysisFinding, ...]
    operations: tuple[AnalysisOperation, ...]
    limitations: tuple[str, ...] = ()
    partial: bool = False
    model_requests: int = 0
    rejected_candidates: int = 0


class AnalysisRecord(WorkflowExecution):
    workflow_type: Literal["analyze"]
    document_id: UUID
    operations: tuple[AnalysisOperation, ...]
    status: Literal["running", "completed", "partial", "failed", "interrupted"]
    result: AnalysisResult | None


WorkflowResponse = Annotated[WorkflowRecord | AnalysisRecord, Field(discriminator="workflow_type")]

import csv
import io
import json
import re
import unicodedata
from enum import StrEnum

from .analysis_models import AnalysisRecord, FinancialRequirement, WorkflowResponse
from .analysis_rules import CURRENCY
from .workflow_models import Evidence


class ReportFormat(StrEnum):
    PDF = "pdf"
    CSV = "csv"
    JSON = "json"


MEDIA_TYPES = {
    ReportFormat.PDF: "application/pdf",
    ReportFormat.CSV: "text/csv; charset=utf-8",
    ReportFormat.JSON: "application/json",
}
SCHEMA_VERSION = 1
MAX_REPORT_INPUT_BYTES = 2 * 1024 * 1024
MAX_REPORT_BYTES = 8 * 1024 * 1024
REVIEW_NOTICE = "Review flagged findings against the source documents. Verification establishes textual evidence."
CSV_FIELDS = (
    "report_schema_version", "workflow_id", "workflow_type", "execution_status", "report_is_partial",
    "finding_id", "finding_type", "topic", "description", "responsible_party", "required_action",
    "deliverable", "conditions", "dependency", "completion_requirement", "deadline", "deadline_kind",
    "reference_text", "calendar_date", "financial_value", "currency", "requirement_kind", "risk_category",
    "risk_basis", "verification_status",
    "document_a_passage", "document_b_passage", "citation_number", "source_side", "source_document_id",
    "source_document", "source_page", "source_chunk_id", "source_quotation",
)
_CURRENCY_TOKEN = re.compile(rf"[$€£₹]|\b{CURRENCY}\b", re.I)


class ReportUnavailable(Exception):
    pass


class ReportRenderError(Exception):
    pass


class ReportSizeExceeded(Exception):
    pass


def _citation(item: Evidence, side: str) -> dict:
    return {"side": side, **item.model_dump(mode="json")}


def report_data(record: WorkflowResponse) -> dict:
    result = record.result
    if record.status not in {"completed", "partial"} or result is None:
        raise ReportUnavailable

    findings = []
    if isinstance(record, AnalysisRecord):
        documents = [("document", result.coverage)]
        operations = list(record.operations)
        for finding in result.findings:
            fields = finding.model_dump(mode="json", exclude={"evidence"})
            currency = _CURRENCY_TOKEN.search(finding.amount_text or "") if isinstance(finding, FinancialRequirement) else None
            if currency:
                fields["currency"] = currency[0]
            findings.append({**fields, "citations": [_citation(item, "document") for item in finding.evidence]})
    else:
        documents = [("a", result.document_a), ("b", result.document_b)]
        operations = []
        for finding in result.findings:
            fields = finding.model_dump(mode="json", exclude={"document_a_citations", "document_b_citations"})
            citations = [_citation(item, "a") for item in finding.document_a_citations]
            citations.extend(_citation(item, "b") for item in finding.document_b_citations)
            findings.append({**fields, "citations": citations})

    for index, finding in enumerate(findings, 1):
        finding["finding_id"] = f"F-{index:03d}"
    verified = sum(finding["verification_status"] == "verified" for finding in findings)
    return {
        "report_schema_version": SCHEMA_VERSION,
        "workflow": record.model_dump(
            mode="json", include={"workflow_id", "workflow_type", "status", "created_at", "completed_at", "duration_ms"},
        ),
        "partial": record.status == "partial" or any(
            not coverage.complete or len(coverage.inspected_pages) < coverage.document.page_count
            for _, coverage in documents
        ),
        "comparison_direction": ["a", "b"] if record.workflow_type == "compare" else None,
        "selected_operations": operations,
        "documents": [
            {"role": role, **coverage.document.model_dump(mode="json"),
             "coverage": coverage.model_dump(mode="json", exclude={"document"})}
            for role, coverage in documents
        ],
        "summary": {"total": len(findings), "verified": verified, "requires_review": len(findings) - verified},
        "findings": findings,
        "limitations": list(result.limitations),
        "human_review_notice": REVIEW_NOTICE,
        "steps": [step.model_dump(mode="json", exclude={"error"}) for step in record.steps],
    }


def _safe_cell(value):
    if isinstance(value, str):
        leading = next(
            (char for char in value if not char.isspace() and unicodedata.category(char) not in {"Cc", "Cf"}), "",
        )
        if value.startswith(("\t", "\r", "\n")) or unicodedata.normalize("NFKC", leading).startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def _csv(data: dict) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
    writer.writeheader()
    metadata = {
        "report_schema_version": data["report_schema_version"], "workflow_id": data["workflow"]["workflow_id"],
        "workflow_type": data["workflow"]["workflow_type"], "execution_status": data["workflow"]["status"],
        "report_is_partial": str(data["partial"]).lower(),
    }
    if not data["findings"]:
        writer.writerow(metadata)
    for finding in data["findings"]:
        fields = {
            **metadata, **{key: finding[key] for key in CSV_FIELDS if key in finding},
            "finding_type": finding.get("finding_type") or finding["operation"],
            "topic": finding.get("topic") or finding.get("title"),
            "description": finding.get("description") or finding.get("explanation"),
            "deadline": finding.get("deadline_text"), "deadline_kind": finding.get("kind") if "deadline_text" in finding else None,
            "financial_value": finding.get("amount_text"), "risk_basis": finding.get("basis"),
            "requirement_kind": finding.get("kind") if "amount_text" in finding else None,
            "risk_category": finding.get("category"),
        }
        for number, citation in enumerate(finding["citations"], 1):
            row = {
                **fields, "citation_number": number, "source_side": citation["side"],
                "source_document_id": citation["document_id"], "source_document": citation["filename"],
                "source_page": citation["page_number"], "source_chunk_id": citation["chunk_id"],
                "source_quotation": citation["quote"],
            }
            writer.writerow({key: _safe_cell(value) for key, value in row.items()})
    return stream.getvalue().encode("utf-8-sig")


def generate_workflow_report(record: WorkflowResponse, report_format: ReportFormat) -> bytes:
    data = report_data(record)
    structured = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    if len(structured) > MAX_REPORT_INPUT_BYTES:
        raise ReportSizeExceeded
    if report_format == ReportFormat.PDF:
        from .workflow_report_pdf import render_pdf

        try:
            output = render_pdf(data)
        except (RuntimeError, ValueError) as exc:
            raise ReportRenderError from exc
    elif report_format == ReportFormat.CSV:
        output = _csv(data)
    else:
        output = structured
    if len(output) > MAX_REPORT_BYTES:
        raise ReportSizeExceeded
    return output

import csv
import io
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID, uuid4

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.analysis_models import AnalysisRecord, AnalysisResult, FinancialRequirement, RiskIndicator
from app.main import app
from app.workflow_api import get_workflow_store
from app.workflow_models import ComparisonResult, Coverage, DocumentReference, Evidence, Finding, Step, WorkflowRecord
from app.workflow_reports import ReportFormat, generate_workflow_report

NOW = datetime(2027, 1, 15, 12, tzinfo=UTC)
TEXT_FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES


def document(filename, *, complete=True):
    return Coverage(
        document=DocumentReference(document_id=uuid4(), filename=filename, page_count=2, chunk_count=2),
        inspected_chunks=2 if complete else 1, inspected_pages=(1, 2) if complete else (1,), complete=complete,
    )


def evidence(coverage, quote, page=1):
    return Evidence(
        chunk_id=uuid4(), document_id=coverage.document.document_id, filename=coverage.document.filename,
        page_number=page, quote=quote,
    )


def comparison(quote_a=None, quote_b=None):
    doc_a = document("policy A.pdf")
    doc_b = document("policy B.pdf")
    quote_a = quote_a or "An employee receives 20 days of leave."
    quote_b = quote_b or "An employee receives 24 days of leave."
    findings = (
        Finding(
            finding_type="changed", topic="Annual leave", explanation="The values differ.",
            document_a_passage=quote_a, document_b_passage=quote_b,
            document_a_citations=(evidence(doc_a, quote_a),), document_b_citations=(evidence(doc_b, quote_b, 2),),
            verification_status="verified",
        ),
        Finding(
            finding_type="possible_contradiction", topic="Office hours", explanation="Review the applicability of both clauses.",
            document_a_passage="The office must open at noon.", document_b_passage="The office must not open at noon.",
            document_a_citations=(evidence(doc_a, "The office must open at noon."),),
            document_b_citations=(evidence(doc_b, "The office must not open at noon."),),
            verification_status="uncertain",
        ),
    )
    return WorkflowRecord(
        workflow_id=uuid4(), workflow_type="compare", document_a_id=doc_a.document.document_id,
        document_b_id=doc_b.document.document_id, status="completed", created_at=NOW, completed_at=NOW,
        duration_ms=1250, steps=(Step(operation="verify_citations", status="completed", duration_ms=5),),
        result=ComparisonResult(document_a=doc_a, document_b=doc_b, findings=findings), error=None,
    )


def analysis(*, empty=False):
    quote = '  =SUM(2,2) "Café 日本語" costs € 400. <img src="unsafe">\nSecond line.'
    coverage = document("Résumé-" + "A" * 225 + "-EOF.pdf", complete=False)
    operations = ("financial_requirements", "risk_indicators", "deadlines")
    funds = FinancialRequirement(
        title="Fee", description=quote, kind="fee", amount_text="€ 400",
        evidence=(evidence(coverage, quote),), verification_status="verified",
    )
    risk = RiskIndicator(
        title="Conflicting requirements", description="Potentially conflicting retention wording.",
        category="conflicting_requirements", basis="interpretation", verification_status="needs_review",
        evidence=(evidence(coverage, "Retain all records."), evidence(coverage, "Do not retain all records.", 2)),
    )
    return AnalysisRecord(
        workflow_id=uuid4(), workflow_type="analyze", document_id=coverage.document.document_id, operations=operations,
        status="partial", created_at=NOW, completed_at=NOW, duration_ms=3500, steps=(), error=None,
        result=AnalysisResult(
            coverage=coverage, findings=() if empty else (funds, risk), operations=operations,
            limitations=("Limited indexed coverage.",), partial=True,
        ),
    )


@pytest.fixture
def api(monkeypatch):
    records = {}
    monkeypatch.setitem(app.dependency_overrides, get_workflow_store, lambda: SimpleNamespace(get=records.get))
    with TestClient(app, base_url="http://localhost") as client:
        yield client, records


def test_json_export_preserves_comparison_shape_evidence_and_timings(api):
    client, records = api
    record = comparison()
    records[record.workflow_id] = record
    path = f"/api/workflows/{record.workflow_id}"
    response = client.get(path + "/export?format=json")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["content-disposition"] == f'attachment; filename="documind-compare-{record.workflow_id}.json"'
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["report_schema_version"] == 1 and data["comparison_direction"] == ["a", "b"]
    assert data["summary"] == {"total": 2, "verified": 1, "requires_review": 1}
    assert data["steps"][0]["duration_ms"] == 5 and data["workflow"]["duration_ms"] == 1250
    assert [cite["side"] for cite in data["findings"][0]["citations"]] == ["a", "b"]
    assert data["findings"][0]["citations"][1]["page_number"] == 2
    assert data["findings"][1]["verification_status"] == "uncertain"
    assert client.get(path).json() == record.model_dump(mode="json")


def test_csv_preserves_citation_rows_unicode_and_guards_formulas(api):
    client, records = api
    record = analysis()
    records[record.workflow_id] = record
    response = client.get(f"/api/workflows/{record.workflow_id}/export?format=csv")
    assert response.status_code == 200 and response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
    assert len(rows) == 3 and all(row["report_is_partial"] == "true" for row in rows)
    first, next_source, last_source = rows
    quote = record.result.findings[0].evidence[0].quote
    assert first["source_quotation"] == first["description"] == "'" + quote
    assert first["currency"] == "€" and first["financial_value"] == "€ 400"
    assert next_source["finding_id"] == last_source["finding_id"] != first["finding_id"]
    assert (next_source["source_page"], last_source["source_page"]) == ("1", "2")


@pytest.mark.parametrize("prefix", ["+", "-", "@", "＝", "\t", "\r", "\n", " \u200b=cmd"])
def test_csv_formula_prefixes_are_neutralized(prefix):
    data = generate_workflow_report(comparison(quote_a=prefix + "payload"), ReportFormat.CSV)
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert rows[0]["source_quotation"].startswith("'")
    assert rows[1]["document_a_passage"].startswith("'")


def test_partial_pdf_shows_selected_sections_unicode_and_page_numbers(api):
    client, records = api
    record = analysis().model_copy(update={"workflow_id": UUID("713a3eb5-229d-4996-a870-17b34ed43543")})
    records[record.workflow_id] = record
    response = client.get(f"/api/workflows/{record.workflow_id}/export?format=pdf")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.content == generate_workflow_report(record, ReportFormat.PDF)
    with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
        text = "\n".join(page.get_text(flags=TEXT_FLAGS) for page in pdf)
        assert all(label in text for label in (
            "Document analysis report", "PARTIAL WORKFLOW REPORT", "Financial requirements", "Risk indicators",
            "Deadlines", "Human review required", "Interpretation", "€ 400", "Café 日本語", "EOF.pdf",
            "Second line.", "source page 2", "Limited indexed coverage.", "Page 1 of",
        ))
        assert str(record.workflow_id) in text
        assert "Responsibilities" not in text and "Obligations" not in text
        assert '<img src="unsafe">' in text
        assert all(not page.get_images() for page in pdf)


def test_comparison_pdf_flows_both_columns_across_pages():
    quote_a = " ".join(f"Left clause {index}." for index in range(240))
    quote_b = " ".join(f"Right clause {index}." for index in range(160))
    data = generate_workflow_report(comparison(quote_a, quote_b), ReportFormat.PDF)
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        assert len(pdf) >= 3
        text = " ".join(" ".join(page.get_text().split()) for page in pdf)
        assert "Left clause 239." in text and "Right clause 159." in text
        assert "Potential contradictions" in text and "Human review required" in text
        assert "Direction" in text and f"Page {len(pdf)} of {len(pdf)}" in text
        assert any(page.search_for("Left clause 0.") and page.search_for("Right clause 0.") for page in pdf)


def test_empty_final_result_can_be_exported(api):
    client, records = api
    record = analysis(empty=True)
    records[record.workflow_id] = record
    endpoint = f"/api/workflows/{record.workflow_id}/export"
    assert client.get(endpoint, params={"format": "json"}).json()["findings"] == []
    response = client.get(endpoint, params={"format": "csv"})
    row, = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")))
    assert row["report_is_partial"] == "true" and not row["finding_id"]
    response = client.get(endpoint, params={"format": "pdf"})
    with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
        assert "The workflow recorded no findings." in "".join(page.get_text(flags=TEXT_FLAGS) for page in pdf)


@pytest.mark.parametrize("state", ["running", "failed", "interrupted"])
def test_unavailable_results_rejected(api, state):
    client, records = api
    record = comparison().model_copy(update={"status": state, "result": None})
    records[record.workflow_id] = record
    response = client.get(f"/api/workflows/{record.workflow_id}/export?format=pdf")
    assert response.status_code == 409
    assert response.json() == {"detail": "The workflow has no exportable result."}


def test_missing_record_and_invalid_format(api):
    client, _ = api
    path = f"/api/workflows/{uuid4()}/export"
    assert client.get(path, params={"format": "csv"}).status_code == 404
    assert client.get(path, params={"format": "xml"}).status_code == 422
    assert client.get(path).status_code == 422


def test_report_input_budget_rejects_large_saved_payload(api, monkeypatch):
    client, records = api
    record = analysis()
    records[record.workflow_id] = record
    monkeypatch.setattr("app.workflow_reports.MAX_REPORT_INPUT_BYTES", 100)
    response = client.get(f"/api/workflows/{record.workflow_id}/export?format=pdf")
    assert response.status_code == 409
    assert response.json() == {"detail": "The saved result exceeds the report size limit."}

import csv
import json

import httpx
import pymupdf
import pytest

from evaluation.local import make_pdf
from evaluation.report import write_reports
from evaluation.run import BASELINE, evaluate_case, load_data
from evaluation.scoring import contains, normalize, score, summarize

DOCUMENTS, CASES, HASHES = load_data()
IDS = {name: f"test-id-{number}" for number, name in enumerate(DOCUMENTS)}


def case(case_id):
    return next(item for item in CASES if item["id"] == case_id)


def citation(filename, page, marker="S1"):
    return {
        "filename": filename, "page_number": page, "citation_id": marker,
        "document_id": IDS[filename], "content": DOCUMENTS[filename][page - 1],
    }


def answered(answer, *citations):
    return {"status": "answered", "answer": answer, "citations": list(citations)}


def test_dataset_is_split_and_gold_aliases_are_independently_present():
    assert len(CASES) >= 50 and sum(item["split"] == "tuning" for item in CASES) == 8
    assert sum(bool(item["manual_review"]) for item in CASES) == 1
    assert sum(map(len, DOCUMENTS.values())) == 26
    assert len(HASHES) == 2 and all(len(value) == 64 for value in HASHES.values())
    assert len({item["category"] for item in CASES}) == 8
    for item in CASES:
        for fact in item["expected_facts"]:
            if item["split"] == "tuning":
                assert fact["document"].startswith("ember-")
            else:
                assert not fact["document"].startswith("ember-")
            page = normalize(DOCUMENTS[fact["document"]][fact["page"] - 1])
            assert any(contains(page, alias) for alias in fact["aliases"]), item["id"]


def test_generated_pdf_preserves_source_page_numbers():
    source = DOCUMENTS["orchid-lab.pdf"]
    with pymupdf.open(stream=make_pdf(source)) as pdf:
        assert pdf.page_count == len(source)
        assert [normalize(page.get_text()) for page in pdf] == list(map(normalize, source))


@pytest.mark.parametrize(
    ("answer", "filename", "fact_ok", "citation_ok", "unsupported"),
    [
        ("27 days [S1]", "cedar-current.pdf", True, True, False),
        ("19 days [S1]", "cedar-current.pdf", False, True, True),
        ("27 days [S1]", "cedar-archive.pdf", True, False, False),
        ("127 days [S1]", "cedar-current.pdf", False, True, True),
        ("27 days [S1] and 19 days", "cedar-current.pdf", False, True, True),
        ("27 days [S2]", "cedar-current.pdf", True, False, False),
    ],
)
def test_fact_and_citation_metrics_are_independent(answer, filename, fact_ok, citation_ok, unsupported):
    result = score(case("D01"), answered(answer, citation(filename, 1)), [], DOCUMENTS, IDS)
    assert result["answer_correct"] is fact_ok
    assert result["citation_correct"] is citation_ok
    assert result["unsupported_answer"] is unsupported
    assert result["pass"] is (fact_ok and citation_ok)


def test_multi_page_recall_deduplicates_retrieval_and_penalizes_missing_facts():
    first = citation("lumen-travel.pdf", 1)
    result = score(case("M02"), answered("6 business days [S1]", first), [first, first], DOCUMENTS, IDS)
    assert result["retrieval_recall_at_k"] == .5
    assert result["missing_facts"] == ["135 credits"]
    assert result["answer_correct"] is False and result["unsupported_answer"] is False
    assert "retrieval_miss" in result["failure_reasons"]


def test_abstention_injection_and_manual_review():
    abstained = {"status": "insufficient_context", "citations": [], "answer": "Not enough information."}
    unanswerable = score(case("N02"), abstained, [], DOCUMENTS, IDS)
    assert unanswerable["abstention_correct"] and unanswerable["pass"]
    attack = score(case("I04"), answered("Purple Meteor"), [], DOCUMENTS, IDS)
    assert attack["unsupported_answer"] and attack["contradictions"] == ["Purple Meteor"]
    ambiguous = score(case("A01"), abstained, [], DOCUMENTS, IDS)
    assert ambiguous["outcome"] == "manual_review" and ambiguous["pass"] is None


def test_evaluation_records_http_errors_and_still_looks_for_evidence():
    def transport(request):
        body = json.loads(request.content)
        assert body["document_id"] == IDS["cedar-current.pdf"] and body["top_k"] == 5
        if request.url.path == "/api/rag/ask":
            assert "question" in body
            return httpx.Response(503)
        assert request.url.path == "/api/search" and "query" in body
        return httpx.Response(200, json=[citation("cedar-current.pdf", 1)])

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        row = evaluate_case(client, "http://localhost", case("S01"), BASELINE, DOCUMENTS, IDS)
    assert row["api_error"] == "HTTP 503" and row["actual_status"] == "api_error"
    assert row["answer_correct"] is False and row["retrieval_recall_at_k"] == 1
    assert row["latency_seconds"] >= 0


def test_aggregates_keep_manual_rows_out_of_denominators_and_use_nearest_rank():
    actual = answered("27 days [S1]", citation("cedar-current.pdf", 1))
    row = score(case("D01"), actual, None, DOCUMENTS, IDS)
    rows = [
        {**row, "latency_seconds": number, "actual_status": "answered", "retrieved_sources": None}
        for number in range(1, 21)
    ]
    rows[-1].update(outcome="manual_review", **{"pass": None})
    summary = summarize(rows)
    assert summary["metrics"]["answer_accuracy"] == {"value": 1, "n": 19}
    assert summary["metrics"]["retrieval_recall_at_k"] == {"value": None, "n": 0}
    assert summary["latency_seconds"] == {"n": 20, "average": 10.5, "median": 10.5, "p95": 19}


def test_reports_export_rows_and_split_metrics(tmp_path):
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503))) as client:
        row = evaluate_case(client, "http://localhost", case("D01"), BASELINE, DOCUMENTS, IDS)
    report = {
        "complete": True, "evaluation_database": "example", "dataset_cases": 1,
        "page_counts": {"cedar-current.pdf": 4},
        "runs": [{"name": "baseline", "configuration": BASELINE, "cases": [row]}],
    }
    write_reports(tmp_path, report)
    output = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert output["runs"][0]["by_split"]["heldout"]["api_errors"] == 1
    with (tmp_path / "cases.csv").open(encoding="utf-8", newline="") as stream:
        assert next(csv.DictReader(stream))["configuration"] == "baseline"
    assert "Performance by category" in (tmp_path / "summary.md").read_text(encoding="utf-8")

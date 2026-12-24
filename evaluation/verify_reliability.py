"""Verify hardening and independent extraction cases against isolated local services."""

import argparse
import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from socket import socket
from time import monotonic, sleep

import httpx
import pymupdf

from . import local
from .run import BASELINE
from .verify_workflow import POLICY_A, POLICY_B

TERMS = (
    "Volunteer leave: Staff receive 3 paid volunteer leave days per year.",
    "Study breaks: Trainees may take 4 unpaid leave days.",
    "Salary policy: The company pays engineers a salary of USD 4,100 per month.",
    "The client must pay the agreed invoice within 20 calendar days after acceptance.",
    "The reimbursement allowance is EUR 120 per visit.",
    "Quality review: All shift supervisors must sign the handover record.",
    "The handover record must be filed promptly.",
)


def closed_port() -> int:
    with socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def check_status(response: httpx.Response, expected: int) -> None:
    assert response.status_code == expected, (response.request.url.path, response.status_code)
    assert response.headers.get("x-request-id")


def verify_analysis_result(record: dict) -> dict:
    findings = record["result"]["findings"]
    finance = {
        (item["evidence"][0]["page_number"], item["kind"], item["amount_text"])
        for item in findings if item["operation"] == "financial_requirements"
    }
    expected = {(3, "payment_term", "USD 4,100"), (4, "payment_term", None),
                (5, "reimbursement_limit", "EUR 120")}
    assert finance == expected, finance
    parties = {
        (item["evidence"][0]["page_number"], item["responsible_party"])
        for item in findings if item["operation"] == "responsibilities"
    }
    assert (6, "All shift supervisors") in parties
    unclear_pages = {
        item["evidence"][0]["page_number"] for item in findings if item.get("category") == "unclear_responsibility"
    }
    assert 7 in unclear_pages and 6 not in unclear_pages
    assert any(item["evidence"][0]["page_number"] == 4 and item.get("deadline_text") == "within 20 calendar days after acceptance"
               for item in findings)
    assert all(cite["quote"] in TERMS[cite["page_number"] - 1] for item in findings for cite in item["evidence"])
    return {"financial_ground_truth": len(expected), "named_and_ambiguous_roles_verified": 2,
            "leave_exclusions_verified": 2, "status": record["status"], "findings": len(findings),
            "limitations": record["result"]["limitations"]}


def exports(client, endpoint, record):
    urls = {kind: f"{endpoint}/export?format={kind}" for kind in ("json", "csv", "pdf")}
    responses = {kind: client.get(url) for kind, url in urls.items()}
    for kind, response in responses.items():
        check_status(response, 200)
        assert response.headers["content-disposition"].endswith(f'.{kind}"')
    structured = responses["json"].json()
    assert len(structured["findings"]) == len(record["result"]["findings"])
    rows = list(csv.DictReader(io.StringIO(responses["csv"].content.decode("utf-8-sig"))))
    assert len(rows) == sum(len(item["citations"]) for item in structured["findings"])
    with pymupdf.open(stream=responses["pdf"].content, filetype="pdf") as report:
        assert "DocuMind AI" in report[0].get_text()
        pages = len(report)
    return {"pdf_pages": pages, "csv_citations": len(rows), "json_findings": len(structured["findings"])}


def verify(output):
    database = local.prepare_database()
    report = {"database": database.database}
    original_ollama = local.OLLAMA
    with httpx.Client(timeout=125, trust_env=False) as client:
        report["models"] = local.model_metadata(client)
        with local.run_api(database, BASELINE) as base:
            ids = local.seed_documents(client, base, {
                "Synthetic Policy A.pdf": POLICY_A, "Synthetic Policy B.pdf": POLICY_B,
                "Independent terms.pdf": TERMS,
            })
            terms = ids["Independent terms.pdf"]
            policy = ids["Synthetic Policy A.pdf"]
            stats = client.get(f"{base}/api/documents/stats")
            check_status(stats, 200)
            assert stats.json() == {"document_count": 3, "indexed_page_count": 19, "indexed_chunk_count": 19}
            report["stats"] = stats.json()
            upload = f"{base}/api/documents/upload"
            check_status(client.post(upload, files={"file": ("broken.pdf", b"%PDF-1.7\ninvalid")}), 400)
            check_status(client.post(upload, files={"file": ("oversized.pdf", b"x" * (10 * 1024 * 1024 + 1))}), 413)
            check_status(client.post(f"{base}/api/chat", json={"question": "x" * 17000}), 413)
            check_status(client.get(f"{base}/api/documents/not-a-uuid"), 422)
            check_status(client.get(f"{base}/api/health", headers={"Origin": "https://example.invalid"}), 403)
            assert client.get(f"{base}/api/documents/stats").json() == report["stats"]
            report["rejections"] = {"malformed_pdf": 400, "large_pdf": 413, "large_json": 413,
                                    "invalid_uuid": 422, "cross_site": 403, "unchanged_statistics": True}

            with ThreadPoolExecutor() as pool:
                active = pool.submit(client.post, f"{base}/api/workflows/analyze", json={
                    "document_id": terms, "operations": ["obligations", "responsibilities", "risk_indicators",
                                                         "financial_requirements", "deadlines"],
                })
                started = monotonic()
                while monotonic() - started < 8:
                    listing = client.get(f"{base}/api/workflows").raise_for_status().json()
                    if any(item["status"] == "running" for item in listing):
                        break
                    sleep(0.05)
                else:
                    raise AssertionError("The analysis did not enter the running state.")
                busy = client.post(f"{base}/api/chat", json={"question": "Synthetic concurrent request"})
                check_status(busy, 503)
                assert busy.headers["retry-after"] == "5"
                analysis = active.result(timeout=110)
            check_status(analysis, 201)
            record = analysis.json()
            report["independent_analysis"] = verify_analysis_result(record)
            report["busy"] = 503
            comparison = client.post(f"{base}/api/workflows/compare", json={
                "document_a_id": policy, "document_b_id": ids["Synthetic Policy B.pdf"],
            })
            check_status(comparison, 201)
            pair = comparison.json()
            assert pair["status"] == "completed" and len(pair["result"]["findings"]) == 6
            report["comparison_findings"] = 6
            history = client.get(f"{base}/api/workflows?limit=10&offset=0")
            check_status(history, 200)
            assert {item["workflow_id"] for item in history.json()} == {record["workflow_id"], pair["workflow_id"]}
            for item in (record, pair):
                endpoint = f"{base}/api/workflows/{item['workflow_id']}"
                assert client.get(endpoint).raise_for_status().json() == item
                report[f"{item['workflow_type']}_exports"] = exports(client, endpoint, item)
            check_status(client.get(f"{endpoint}/export?format=unsupported"), 422)

        try:
            local.OLLAMA = f"http://127.0.0.1:{closed_port()}"
            with local.run_api(database, BASELINE) as base:
                down = client.post(f"{base}/api/search", json={"query": "Paid leave", "document_id": policy})
                check_status(down, 503)
                assert down.json() == {"detail": "Ollama is unavailable."}
                report["ollama_unavailable"] = down.status_code
        finally:
            local.OLLAMA = original_ollama
        with local.run_api(database.set(port=closed_port()), BASELINE) as base:
            down = client.get(f"{base}/api/documents/stats")
            check_status(down, 503)
            assert down.json() == {"detail": "The database is unavailable."}
            report["database_unavailable"] = down.status_code
        with local.run_api(database, BASELINE) as base:
            payload = {"document_id": policy, "question": "How many paid annual leave days do employees receive per year?"}
            recovered_stats = client.get(f"{base}/api/documents/stats")
            check_status(recovered_stats, 200)
            assert recovered_stats.json() == report["stats"]
            sources = client.post(f"{base}/api/search", json={
                "query": payload["question"], "document_id": policy,
            }).raise_for_status().json()
            answer = client.post(f"{base}/api/rag/ask", json=payload).raise_for_status().json()
            assert any(item["page_number"] == 1 for item in sources)
            assert answer["status"] == "answered" and "20" in answer["answer"]
            assert answer["citations"][0]["page_number"] == 1
            report["recovery"] = {"statistics": 200, "semantic_search": 200, "rag": "answered", "rag_source_page": 1}

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    output = parser.parse_args().output
    if output.exists():
        parser.error("Choose a new output path.")
    verify(output)


if __name__ == "__main__":
    main()

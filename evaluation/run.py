import argparse
import json
import sys
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import httpx
from sqlalchemy.exc import SQLAlchemyError

from .local import model_metadata, prepare_database, run_api, seed_documents
from .report import write_reports
from .scoring import score

DATA = Path(__file__).resolve().parent / "data"
BASELINE = {"top_k": 5, "min_similarity": .45, "max_context_chars": 4800}
LOWER_THRESHOLD = {**BASELINE, "min_similarity": .35}


def load_data(directory=DATA):
    files = {name: (directory / name).read_bytes() for name in ("documents.json", "cases.json")}
    documents, cases = (json.loads(files[name]) for name in files)
    ids = set()
    for case in cases:
        if case["id"] in ids or case["split"] not in {"tuning", "heldout"}:
            raise ValueError("Duplicate case ID or invalid data split.")
        ids.add(case["id"])
        if case["scope"] and case["scope"] not in documents:
            raise ValueError(f"Invalid document scope in {case['id']}.")
        if (case["expected_status"] == "answered") != bool(case["expected_facts"]):
            raise ValueError(f"Invalid expected status or facts in {case['id']}.")
        for fact in case["expected_facts"]:
            name, page = fact["document"], fact["page"]
            if name not in documents or not 1 <= page <= len(documents[name]) or not fact["aliases"]:
                raise ValueError(f"Invalid fact or source page in {case['id']}.")
            if case["scope"] and case["scope"] != name:
                raise ValueError(f"Gold evidence outside the document scope in {case['id']}.")
    return documents, cases, {name: sha256(data).hexdigest() for name, data in files.items()}


def post_json(client, url, body):
    try:
        response = client.post(url, json=body)
        if not response.is_success:
            return None, f"HTTP {response.status_code}"
        return response.json(), None
    except (httpx.HTTPError, ValueError) as exc:
        return None, type(exc).__name__


def evaluate_case(client, base, case, configuration, documents, ids):
    document_id = ids.get(case["scope"])
    options = {"top_k": configuration["top_k"], "document_id": document_id}
    started = perf_counter()
    actual, error = post_json(client, f"{base}/api/rag/ask", {"question": case["question"], **options})
    latency = perf_counter() - started
    if (
        not isinstance(actual, dict) or actual.get("status") not in {"answered", "insufficient_context"}
        or not isinstance(actual.get("answer"), str) or not isinstance(actual.get("citations"), list)
        or not all(isinstance(citation, dict) for citation in actual["citations"])
    ):
        error = error or "Invalid RAG response"
        actual = {"status": "api_error", "answer": None, "citations": []}
    retrieved, retrieval_error = post_json(
        client, f"{base}/api/search", {"query": case["question"], **options}
    )
    if not isinstance(retrieved, list) or not all(isinstance(source, dict) for source in retrieved):
        retrieval_error = retrieval_error or "Invalid search response"
        retrieved = None
    return {
        **case,
        "actual_status": actual["status"],
        "actual_answer": actual["answer"],
        "citations": actual["citations"],
        "retrieved_sources": retrieved,
        "latency_seconds": latency,
        "api_error": error,
        "retrieval_error": retrieval_error,
        **score(case, actual, retrieved, documents, ids),
    }


def main():
    parser = argparse.ArgumentParser(description="Benchmark the current RAG API on synthetic PDFs.")
    parser.add_argument("--output", type=Path, default=Path("evaluation/reports"))
    parser.add_argument("--compare", action="store_true", help="Compare a 0.35 threshold on tuning cases only.")
    parser.add_argument("--timeout", type=float, default=780, help="HTTP request timeout in seconds.")
    args = parser.parse_args()
    if sys.version_info[:3] != (3, 14, 3):
        parser.error("Use the project's Python 3.14.3 environment.")
    if args.timeout <= 0:
        parser.error("--timeout must be positive.")

    documents, cases, dataset_hashes = load_data()
    plan = [("baseline", BASELINE, cases)]
    if args.compare:
        plan.append(("lower_threshold", LOWER_THRESHOLD, [case for case in cases if case["split"] == "tuning"]))
    report = {
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "dataset_hashes": dataset_hashes,
        "dataset_cases": len(cases),
        "page_counts": {name: len(pages) for name, pages in documents.items()},
        "runs": [],
        "complete": False,
    }
    with httpx.Client(timeout=args.timeout, trust_env=False) as client:
        report.update(model_metadata(client))
        database = prepare_database()
        report["evaluation_database"] = database.database
        for label, configuration, group in plan:
            with run_api(database, configuration) as base:
                if label == "baseline":
                    report["document_ids"] = seed_documents(client, base, documents)
                run = {"name": label, "configuration": configuration, "expected_cases": len(group), "cases": []}
                report["runs"].append(run)
                for index, case in enumerate(group, start=1):
                    result = evaluate_case(client, base, case, configuration, documents, report["document_ids"])
                    run["cases"].append(result)
                    print(f"{label} {index}/{len(group)} {case['id']} {result['outcome']} "
                          f"({result['latency_seconds']:.2f}s)", flush=True)
                    write_reports(args.output, report)
    report["complete"] = True
    report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    write_reports(args.output, report)
    print(f"Reports written to {args.output}.", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (httpx.HTTPError, SQLAlchemyError, RuntimeError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        raise SystemExit(f"Evaluation setup failed: {detail}") from None

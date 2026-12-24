"""Run a live synthetic comparison on a fresh local test database."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import httpx

from .local import OLLAMA, model_metadata, prepare_database, run_api, seed_documents
from .run import BASELINE

POLICY_A = (
    "Annual leave entitlement: Employees receive 20 paid annual leave days per year.",
    "Reimbursement limit: Employees may claim up to 300 credits for eligible travel expenses each month.",
    "Submission deadline: Employees must submit reimbursement claims within 14 calendar days of travel.",
    "Emergency contact: Employees must notify the Operations Desk before a planned site closure.",
    "Paper receipt submission: Employees must retain paper receipts for eligible travel expenses.",
    "Weekend remote work: Employees may work remotely on weekends.",
)
POLICY_B = (
    "Annual leave entitlement: Employees receive 24 paid annual leave days per year.",
    "Reimbursement limit: Employees may claim up to 450 credits for eligible travel expenses each month.",
    "Submission deadline: Employees must submit reimbursement claims within 10 calendar days of travel.",
    POLICY_A[3],
    "Accessibility equipment allowance: Employees may claim up to 120 credits each year for accessibility equipment.",
    "Weekend remote work: Employees may not work remotely on weekends.",
)
EXPECTED = {
    "Annual leave entitlement": ("changed", 1, 1, "20", "24"),
    "Reimbursement limit": ("changed", 2, 2, "300", "450"),
    "Submission deadline": ("changed", 3, 3, "14", "10"),
    "Paper receipt submission": ("removed", 5, None, "paper receipts", None),
    "Accessibility equipment allowance": ("added", None, 5, None, "120"),
    "Weekend remote work": ("possible_contradiction", 6, 6, "may work", "may not work"),
}
DOCUMENTS = {
    "phase71-policy-a.pdf": POLICY_A, "phase71-policy-b.pdf": POLICY_B,
    "phase71-prose-a.pdf": (
        "Employees receive 20 paid annual leave days each year.", "Request supplies through the Atlas desk.",
    ),
    "phase71-prose-b.pdf": (
        "Employees receive 24 paid annual leave days each year.", "Request supplies through the Willow desk.",
    ),
}


def compare(client, base, ids, a, b):
    started = perf_counter()
    response = client.post(f"{base}/api/workflows/compare", json={
        "document_a_id": ids[a], "document_b_id": ids[b],
    })
    response.raise_for_status()
    elapsed = round((perf_counter() - started) * 1000)
    record = response.json()
    detail = client.get(f"{base}/api/workflows/{record['workflow_id']}").raise_for_status().json()
    listing = client.get(f"{base}/api/workflows").raise_for_status().json()
    assert detail == record and record in listing
    return {"record": record, "http_latency_ms": elapsed}


def assess(findings, ids):
    passed = set()
    false_positives = []
    correct_citations = citation_count = 0
    unchanged_reported = False
    for finding in findings:
        topic = finding["topic"]
        expected = EXPECTED.get(topic)
        valid = expected is not None and finding["finding_type"] == expected[0] and topic not in passed
        unchanged_reported |= topic == "Emergency contact"
        for index, (side, filename) in enumerate(zip(("a", "b"), tuple(DOCUMENTS)[:2], strict=True), 1):
            value = finding[f"document_{side}_passage"]
            cites = finding[f"document_{side}_citations"]
            citation_count += len(cites)
            expected_page = expected[index] if expected else None
            expected_value = expected[index + 2] if expected else None
            exact = [
                cite["document_id"] == ids[filename] and cite["filename"] == filename
                and cite["page_number"] == expected_page
                and isinstance(expected_page, int)
                and cite["quote"] in DOCUMENTS[filename][expected_page - 1]
                for cite in cites
            ]
            correct_citations += sum(exact)
            if expected_page is None:
                valid &= value is None and not cites
            else:
                valid &= bool(cites) and all(exact) and expected_value in (value or "")
        if valid:
            passed.add(topic)
        else:
            false_positives.append(topic)
    return {
        "expected": EXPECTED, "detected": sorted(passed), "missed": sorted(EXPECTED.keys() - passed),
        "false_positives": false_positives, "correct_citations": correct_citations,
        "returned_citations": citation_count, "unchanged_reported": unchanged_reported,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Select a new output path.")
    with httpx.Client(timeout=130, trust_env=False) as client:
        models = model_metadata(client)
        database = prepare_database()
        with run_api(database, BASELINE) as base:
            ids = seed_documents(client, base, DOCUMENTS)
            structured = compare(client, base, ids, "phase71-policy-a.pdf", "phase71-policy-b.pdf")
            prose = compare(client, base, ids, "phase71-prose-a.pdf", "phase71-prose-b.pdf")
            sampled = client.get(f"{OLLAMA}/api/ps", timeout=5).raise_for_status().json()["models"]
    result = structured["record"]["result"]
    assessment = assess(result["findings"] if result else [], ids)
    prose_result = prose["record"]["result"]
    prose_change_detected = bool(prose_result and any(
        finding["verification_status"] == "verified"
        and "20 paid annual leave days" in (finding["document_a_passage"] or "")
        and "24 paid annual leave days" in (finding["document_b_passage"] or "")
        for finding in prose_result["findings"]
    ))
    data = {
        "database": database.database, "models": models, "document_ids": ids,
        "structured": structured, "prose": prose, "assessment": assessment,
        "prose_numeric_change_detected": prose_change_detected,
        "model_memory_sample": [
            {"name": entry["name"], "resident_bytes": entry["size"], "vram_bytes": entry["size_vram"]}
            for entry in sampled
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    print(json.dumps({
        **assessment, "policy_status": structured["record"]["status"],
        "policy_http_ms": structured["http_latency_ms"], "prose_status": prose["record"]["status"],
        "prose_http_ms": prose["http_latency_ms"], "prose_numeric_change_detected": prose_change_detected,
        "memory": data["model_memory_sample"],
    }, indent=2))
    return int(bool(assessment["missed"] or assessment["false_positives"] or not prose_change_detected))


if __name__ == "__main__":
    raise SystemExit(main())

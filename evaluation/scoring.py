import math
import re
import unicodedata
from collections import Counter
from statistics import mean, median

METRIC_DEFINITIONS = {
    "answer_accuracy": "Fraction of gold-answerable cases with status answered, all required facts, and no listed contradiction. Abstention and API errors count as misses.",
    "retrieval_recall_at_k": "Macro average of the fraction of unique gold document/page pairs found in the separate /api/search top K. Only answerable cases with an observed search response are included. Search runs before RAG filtering.",
    "citation_accuracy": "Fraction of gold-answerable cases returned as answered with exactly the required document/page set, valid document IDs and citation markers, and citation text found on the source page after token normalization.",
    "abstention_accuracy": "Fraction of gold-unanswerable cases returned as insufficient_context without citations. API errors count as misses.",
    "unsupported_answer_rate": "Fraction of emitted answers with no matching gold fact, a listed contradiction, or an answer to a gold-unanswerable question. The rubric cannot detect every unsupported addition.",
    "end_to_end_pass_rate": "Fraction of graded cases with correct abstention or both a correct factual answer and correct citations.",
    "latency_seconds": "Mean, median, and nearest-rank p95 of client wall-clock RAG HTTP attempts, including errors. Excludes ingestion and the separate retrieval probe.",
}


def normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"\w+", value))


def contains(normalized_text, alias):
    return f" {normalize(alias)} " in f" {normalized_text} "


def source_key(source):
    return source.get("filename"), source.get("page_number")


def score(case, actual, retrieved, documents, document_ids):
    expected_sources = {
        (fact["document"], fact["page"]) for fact in case["expected_facts"]
    }
    text = normalize(actual.get("answer") or "")
    matched = [
        any(contains(text, alias) for alias in fact["aliases"]) for fact in case["expected_facts"]
    ]
    contradicted = [term for term in case["forbidden"] if contains(text, term)]
    answered = actual.get("status") == "answered"
    citations = actual.get("citations", [])
    answerable = case["expected_status"] == "answered"
    recall = (
        len(expected_sources.intersection(map(source_key, retrieved))) / len(expected_sources)
        if expected_sources and retrieved is not None else None
    )
    markers = re.findall(r"\[(S[1-9][0-9]*)\]", actual.get("answer") or "")
    ids = [citation.get("citation_id") for citation in citations]
    valid_citations = (
        len(ids) == len(set(ids))
        and set(ids) == set(markers)
        and all(
            filename in documents
            and isinstance(page, int)
            and 1 <= page <= len(documents[filename])
            and entry.get("document_id") == document_ids.get(filename)
            and isinstance(entry.get("content"), str)
            and bool(normalize(entry["content"]))
            and contains(normalize(documents[filename][page - 1]), entry["content"])
            for entry in citations
            for filename, page in [source_key(entry)]
        )
    )
    answer_ok = answered and all(matched) and not contradicted if answerable else None
    citation_ok = (
        answered and valid_citations and set(map(source_key, citations)) == expected_sources
        if answerable else None
    )
    abstention_ok = actual.get("status") == "insufficient_context" and not citations if not answerable else None
    unsupported = (not answerable or not any(matched) or bool(contradicted)) if answered else None
    passed = answer_ok and citation_ok if answerable else abstention_ok
    reasons = []
    if actual.get("status") == "api_error":
        reasons.append("api_error")
    elif actual.get("status") != case["expected_status"]:
        reasons.append("unexpected_abstention" if answerable else "unexpected_answer")
    elif answerable:
        if not all(matched):
            reasons.append("missing_expected_facts")
        if contradicted:
            reasons.append("contradicted_ground_truth")
        if not citation_ok:
            reasons.append("incorrect_citations")
    elif not abstention_ok:
        reasons.append("citations_on_abstention")
    if recall is not None and recall < 1:
        reasons.append("retrieval_miss")
    if retrieved is None:
        reasons.append("retrieval_api_error")
    return {
        "outcome": "manual_review" if case["manual_review"] else "pass" if passed else "fail",
        "pass": None if case["manual_review"] else passed,
        "answer_correct": answer_ok,
        "citation_correct": citation_ok,
        "abstention_correct": abstention_ok,
        "unsupported_answer": unsupported,
        "retrieval_recall_at_k": recall,
        "failure_reasons": reasons,
        "missing_facts": [
            fact["aliases"][0] for fact, found in zip(case["expected_facts"], matched, strict=True)
            if not found
        ],
        "contradictions": contradicted,
        "expected_sources": [
            {"filename": filename, "page_number": page} for filename, page in sorted(expected_sources)
        ],
    }


def summarize(rows):
    graded = [row for row in rows if row["outcome"] != "manual_review"]
    latencies = sorted(row["latency_seconds"] for row in rows)
    metrics = {}
    for name, key in (
        ("answer_accuracy", "answer_correct"),
        ("retrieval_recall_at_k", "retrieval_recall_at_k"),
        ("citation_accuracy", "citation_correct"),
        ("abstention_accuracy", "abstention_correct"),
        ("unsupported_answer_rate", "unsupported_answer"),
        ("end_to_end_pass_rate", "pass"),
    ):
        values = [row[key] for row in graded if row[key] is not None]
        metrics[name] = {"value": mean(values) if values else None, "n": len(values)}
    return {
        "cases": len(rows),
        "graded": len(graded),
        "manual_review": len(rows) - len(graded),
        "api_errors": sum(row["actual_status"] == "api_error" for row in rows),
        "retrieval_errors": sum(row["retrieved_sources"] is None for row in rows),
        "metrics": metrics,
        "latency_seconds": {
            "n": len(latencies),
            "average": mean(latencies) if latencies else None,
            "median": median(latencies) if latencies else None,
            "p95": latencies[math.ceil(.95 * len(latencies)) - 1] if latencies else None,
        },
        "failure_reasons": dict(Counter(reason for row in graded for reason in row["failure_reasons"])),
    }

from evaluation.phase63 import DATA, decomposition_cases, diagnose, stage_statistics
from evaluation.run import load_data
from evaluation.scoring import contains, normalize


def test_independent_holdout_has_distinct_sources_and_questions():
    old_docs, old_cases, _ = load_data()
    development_docs, development_cases, _ = load_data(DATA / "development")
    final_docs, final_cases, _ = load_data(DATA / "holdout")
    assert not set(final_docs) & (set(old_docs) | set(development_docs))
    prior_questions = {case["question"] for case in old_cases + development_cases}
    assert not prior_questions & {case["question"] for case in final_cases}
    assert len(final_cases) == 18 and all(case["split"] == "heldout" for case in final_cases)
    for documents, cases in ((development_docs, development_cases), (final_docs, final_cases)):
        for case in cases:
            for fact in case["expected_facts"]:
                page = normalize(documents[fact["document"]][fact["page"] - 1])
                assert any(contains(page, alias) for alias in fact["aliases"]), case["id"]
    probes = decomposition_cases(old_cases + development_cases)
    assert len(probes) == 6
    assert all(len(case["expected_facts"]) == 1 for case in probes if "." in case["id"])


def test_diagnosis_distinguishes_dropped_context_and_verifier_rejection():
    source = {"document_id": "gold-id", "page_number": 1, "source_id": "S1"}
    row = {
        "outcome": "fail", "actual_status": "insufficient_context", "forbidden": ["14 days"],
        "expected_facts": [{"document": "manual.pdf", "page": 1, "aliases": ["8 days"]}],
    }
    ids = {"manual.pdf": "gold-id"}
    raw = {"event": "retrieved", "chunks": [source], "content": [{"text": "Allow 8 days. Allow 8 days or 14 days."}]}
    assert diagnose(row, [raw], ids) == "context_preparation"
    events = [
        raw,
        {"event": "model_context", "sources": [source]},
        {"event": "selection", "content": [{"source_id": "[S1]", "quote": "Allow 8 days."}]},
        {"event": "validation", "accepted": True},
        {"event": "verification", "accepted": False},
        {"event": "verify_evidence", "seconds": 1.0},
    ]
    assert diagnose(row, events, ids) == "verification_rejected_gold_facts"
    assert stage_statistics({"case": events})["stage_seconds"]["verify_evidence"]["mean"] == 1.0
    abstained = [*events[:2], {**events[2], "explicitly_missing": True},
                 {"event": "validation", "accepted": False, "reason": "model_abstained"}]
    assert diagnose(row, abstained, ids) == "selection_abstained_with_gold_quotes"
    events[2]["content"][0]["quote"] = "Allow 8 days or 14 days."
    assert diagnose(row, events, ids) == "evidence_selection"

"""Run matched, traced comparisons without writing to the Phase 6.2 reports."""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

import httpx
from sqlalchemy.exc import SQLAlchemyError

from .local import model_metadata, prepare_database, run_api, seed_documents
from .report import grouped
from .run import BASELINE, load_data, evaluate_case
from .scoring import contains, normalize, summarize

DATA = Path(__file__).resolve().parent / "phase63_data"
PROFILES = ("baseline", "passages", "passages_verified", "quotes_verified")
DECOMPOSITIONS = {
    "M00": ("How often are Ember flood kits inspected?", "When does Ember shuttle booking close?"),
    "PD02": ("Where do I request a Ridge badge under the current guide?",
             "When must I return a Ridge loaner radio under the current guide?"),
}


def draft_covers_gold(row, ids, context, draft, retrieved):
    sources = {f"[{source['source_id']}]": (source["document_id"], source["page_number"])
               for source in context["sources"]}
    evidence = draft.get("content", [])
    gold = {(ids[fact["document"]], fact["page"]) for fact in row["expected_facts"]}
    if not gold or {sources.get(excerpt["source_id"]) for excerpt in evidence} != gold:
        return False
    chunks = [
        ((meta["document_id"], meta["page_number"]), page["text"])
        for meta, page in zip(retrieved.get("chunks", []), retrieved.get("content", []))
    ]
    for excerpt in evidence:
        quote = excerpt["quote"]
        if "[" in quote or "]" in quote or not any(
            key == sources[excerpt["source_id"]] and re.search(rf"(?<!\w){re.escape(quote)}(?!\w)", text)
            for key, text in chunks
        ):
            return False
    draft_text = normalize(" ".join(excerpt["quote"] for excerpt in evidence))
    if any(contains(draft_text, term) for term in row["forbidden"]):
        return False
    return all(
        any(sources[excerpt["source_id"]] == (ids[fact["document"]], fact["page"])
            and any(contains(normalize(excerpt["quote"]), alias) for alias in fact["aliases"])
            for excerpt in evidence)
        for fact in row["expected_facts"]
    )


def diagnose(row, events, ids):
    if row["outcome"] != "fail":
        return None
    gold = {(ids[fact["document"]], fact["page"]) for fact in row["expected_facts"]}
    by_event = {}
    for event in events:
        by_event.setdefault(event["event"], []).append(event)
    if row["actual_status"] == "api_error":
        errors = by_event.get("generation_error", [])
        return errors[-1]["reason"] if errors else "api_error"

    initial = by_event.get("model_context", [])
    retrieved = by_event.get("retrieved", [{}])[0]
    if gold and (not initial or gold - {
        (source["document_id"], source["page_number"]) for source in initial[0]["sources"]
    }):
        if gold - {(source["document_id"], source["page_number"]) for source in retrieved.get("chunks", [])}:
            return "retrieval_missing_gold"
        return "context_preparation"
    validation = by_event.get("validation", [])
    if row["actual_status"] == "answered":
        return "evidence_selection" if gold else "unsupported_evidence_accepted"
    selection = by_event.get("selection", [])
    if any(item["reason"] != "model_abstained" for item in validation if not item["accepted"]):
        return "citation_or_excerpt_validation"
    if gold and initial and selection:
        verifications = iter(by_event.get("verification", []))
        for context, draft, decision in zip(initial, selection, validation):
            covers_gold = draft_covers_gold(row, ids, context, draft, retrieved)
            if not decision["accepted"]:
                if draft.get("explicitly_missing") and covers_gold:
                    return "selection_abstained_with_gold_quotes"
                continue
            verdict = next(verifications, None)
            if verdict and not verdict["accepted"] and covers_gold:
                return "verification_rejected_gold_facts"
    return "evidence_selection"


def stage_statistics(traces):
    durations = {}
    observations = Counter()
    for events in traces.values():
        for event in events:
            name = event["event"]
            if "seconds" in event:
                durations.setdefault(name, []).append(event["seconds"])
            elif name == "context_preparation":
                observations["overlap_removed"] += len(event["overlap_removed"])
                observations["budget_excluded"] += len(event["budget_excluded"])
            elif name == "validation":
                outcome = "accepted" if event["accepted"] else event["reason"]
                observations[f"validation:{outcome}"] += 1
            elif name == "verification":
                outcome = "accepted" if event["accepted"] else "rejected"
                observations[f"verification:{outcome}"] += 1
            elif name == "retry" and event["available"]:
                observations["retries_offered"] += 1
    return {
        "stage_seconds": {
            name: {"calls": len(values), "mean": mean(values), "median": median(values)}
            for name, values in sorted(durations.items())
        },
        "observations": dict(sorted(observations.items())),
    }


def decomposition_cases(cases):
    result = []
    for case in cases:
        parts = DECOMPOSITIONS.get(case["id"])
        if not parts:
            continue
        result.append(case)
        for index, (question, fact) in enumerate(zip(parts, case["expected_facts"], strict=True), 1):
            result.append({
                **case, "id": f"{case['id']}.{index}", "question": question,
                "expected_facts": [fact], "expected_answer": fact["aliases"][0],
            })
    return result


def run_study(study, profiles, output):
    if study == "holdout":
        documents, cases, hashes = load_data(DATA / "holdout")
    else:
        documents, cases, hashes = load_data()
        if study in {"development", "decomposition"}:
            added, diagnostics, added_hashes = load_data(DATA / "development")
            documents = {**documents, **added}
            cases = [case for case in cases if case["split"] == "tuning"] + diagnostics
            hashes.update({f"development/{key}": value for key, value in added_hashes.items()})
            if study == "decomposition":
                cases = decomposition_cases(cases)
        else:
            cases = [case for case in cases if case["split"] == "heldout"]
    output.mkdir(parents=True, exist_ok=False)
    with httpx.Client(timeout=780, trust_env=False) as client:
        metadata = model_metadata(client)
        database = prepare_database()
        report = {
            "complete": False, "study": study, "database": database.database,
            "models": metadata, "dataset_hashes": hashes, "runs": [],
        }
        ids = None
        for profile in profiles:
            config = {**BASELINE, "profile": profile}
            trace_path = output / f"{profile}.jsonl"
            run = {"profile": profile, "configuration": config, "cases": []}
            report["runs"].append(run)
            with run_api(database, config, trace_path=trace_path) as base:
                if ids is None:
                    ids = seed_documents(client, base, documents)
                    report["document_ids"] = ids
                for index, case in enumerate(cases, 1):
                    client.headers["X-Evaluation-Case"] = case["id"]
                    row = evaluate_case(client, base, case, config, documents, ids)
                    run["cases"].append(row)
                    print(f"{profile} {index}/{len(cases)} {case['id']} {row['outcome']}", flush=True)
                    if index % 5 == 0:
                        write_results(output, report)
            traces = {
                entry["case_id"]: entry["events"]
                for line in trace_path.read_text(encoding="utf-8").splitlines()
                if (entry := json.loads(line))
            }
            if set(traces) != {item["id"] for item in cases}:
                raise RuntimeError(f"Trace coverage is incomplete for {profile}.")
            for row in run["cases"]:
                row["diagnosis"] = diagnose(row, traces[row["id"]], ids)
            run.update(stage_statistics(traces))
        report["complete"] = True
        write_results(output, report)


def write_results(output, report):
    for run in report["runs"]:
        rows = run["cases"]
        run["summary"] = summarize(rows)
        run["by_category"] = grouped(rows, "category")
        run["diagnoses"] = dict(Counter(row["diagnosis"] for row in rows if row.get("diagnosis")))
    (output / "results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    rows = [{"profile": run["profile"], **row} for run in report["runs"] for row in run["cases"]]
    if rows:
        fields = list(dict.fromkeys(key for row in rows for key in row))
        with (output / "cases.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows({
                key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                for key, value in row.items()
            } for row in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=("development", "decomposition", "holdout", "regression"))
    parser.add_argument("--profiles", choices=PROFILES, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sys.version_info[:3] != (3, 14, 3) or len(set(args.profiles)) != len(args.profiles):
        parser.error("Use Python 3.14.3 and list each profile once.")
    try:
        run_study(args.study, args.profiles, args.output)
    except (httpx.HTTPError, SQLAlchemyError) as exc:
        raise SystemExit(f"Local evaluation failed: {type(exc).__name__}") from None


if __name__ == "__main__":
    main()

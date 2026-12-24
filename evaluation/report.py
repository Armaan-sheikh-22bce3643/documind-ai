import csv
import json
from collections import defaultdict
from pathlib import Path

from .scoring import METRIC_DEFINITIONS, summarize


def grouped(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    return {name: summarize(group) for name, group in sorted(groups.items())}


def percent(metric):
    value = metric["value"]
    return "—" if value is None else f"{value:.1%} (n={metric['n']})"


def seconds(value):
    return "—" if value is None else f"{value:.2f}"


def gold_similarity(row):
    if not row["retrieved_sources"] or not row["expected_sources"]:
        return None
    gold = {(source["filename"], source["page_number"]) for source in row["expected_sources"]}
    scores = [
        source["similarity_score"] for source in row["retrieved_sources"]
        if (source["filename"], source["page_number"]) in gold
        and isinstance(source.get("similarity_score"), (int, float))
    ]
    return max(scores, default=None)


def markdown(report):
    lines = [
        "# DocuMind AI RAG benchmark",
        "",
        f"The run is {'complete' if report['complete'] else 'in progress'}.",
        f"The evaluation database is `{report['evaluation_database']}`.",
        f"The corpus contains {len(report['page_counts'])} synthetic PDFs, "
        f"{sum(report['page_counts'].values())} pages, and {report['dataset_cases']} questions.",
        "",
        "## Metrics",
        "",
    ]
    for name, description in METRIC_DEFINITIONS.items():
        lines.append(f"- **{name}**. {description}")
    lines.extend(["", "Manual-review cases are excluded from quality metrics and included in latency."])

    for run in report["runs"]:
        config = run["configuration"]
        lines.extend([
            "", f"## {run['name'].replace('_', ' ').title()}", "",
            f"K={config['top_k']}, minimum similarity={config['min_similarity']}, "
            f"context budget={config['max_context_chars']} characters.",
            "",
            "| Split | Graded | Answer accuracy | Recall@K | Citation accuracy | Abstention accuracy | Unsupported rate | Pass rate | Mean / median / p95 (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for name, summary in run["by_split"].items():
            metrics = summary["metrics"]
            latency = summary["latency_seconds"]
            values = " | ".join(percent(metrics[key]) for key in list(METRIC_DEFINITIONS)[:-1])
            timing = " / ".join(seconds(latency[key]) for key in ("average", "median", "p95"))
            lines.append(f"| {name} | {summary['graded']} | {values} | {timing} |")
        lines.extend([
            "", "### Performance by category", "",
            "| Split | Category | Graded | Pass rate | Answer accuracy | Recall@K | Citation accuracy | Abstention accuracy | Unsupported rate |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for split, categories in run["by_split_and_category"].items():
            for category, summary in categories.items():
                metrics = summary["metrics"]
                keys = ("end_to_end_pass_rate", *list(METRIC_DEFINITIONS)[:5])
                values = " | ".join(percent(metrics[key]) for key in keys)
                lines.append(f"| {split} | {category} | {summary['graded']} | {values} |")
        heldout = run["by_split"].get("heldout")
        comparison = heldout or run["by_split"].get("tuning", {})
        failures = comparison.get("failure_reasons", {})
        lines.extend(["", "Failure signals can overlap."])
        if failures:
            lines.append("")
            lines.extend(f"- `{reason}` · {count}" for reason, count in sorted(failures.items()))

        variants = defaultdict(list)
        for case in run["cases"]:
            if case["variant_group"] and case["split"] == "heldout":
                variants[case["variant_group"]].append(case)
        if variants:
            lines.extend(["", "### Wording variants", ""])
            for group, rows in sorted(variants.items()):
                forms = "; ".join(
                    f"{row['id']} ({row['category']}) → {row['actual_status']}"
                    + (f", Recall@K {row['retrieval_recall_at_k']:.0%}"
                       if row["retrieval_recall_at_k"] is not None else "")
                    + (f", best gold similarity {similarity:.3f}"
                       if (similarity := gold_similarity(row)) is not None else "")
                    for row in rows
                )
                lines.append(f"- **{group}**. {forms}.")
        lines.extend(["", "### Failed and ambiguous examples", ""])
        relevant = [row for row in run["cases"] if row["split"] == ("heldout" if heldout else "tuning")]
        failures = [row for row in relevant if row["outcome"] == "fail"]
        manual = [row for row in relevant if row["outcome"] == "manual_review"]
        for row in failures[:8] + manual:
            reasons = ", ".join(row["failure_reasons"]) or "manual judgment"
            lines.append(f"- **{row['id']}** · {row['question']} Expected {row['expected_status']}; "
                         f"got {row['actual_status']} ({reasons}).")
            if row["expected_answer"]:
                lines.append(f"  Expected facts were {row['expected_answer']}.")
            if row["actual_status"] == "answered":
                excerpt = " ".join(row["actual_answer"].split())
                suffix = "…" if len(excerpt) > 220 else ""
                lines.append(f"  The API returned “{excerpt[:220]}{suffix}”")
            if row["manual_review"]:
                lines.append(f"  {row['manual_review']}")
        if not failures and not manual:
            lines.append("No failed or manually reviewed rows in this split so far.")

        full_recall_abstentions = [
            row for row in relevant
            if row["expected_status"] == "answered" and row["actual_status"] == "insufficient_context"
            and row["retrieval_recall_at_k"] == 1
        ]
        eligible = sum(
            value is not None and value >= config["min_similarity"]
            for value in map(gold_similarity, full_recall_abstentions)
        )
        if full_recall_abstentions:
            lines.extend([
                "",
                f"{len(full_recall_abstentions)} answerable questions abstained despite full raw retrieval recall. "
                f"In {eligible} of those, at least one gold page also met the similarity cutoff in the search probe. "
                "The probe does not establish which chunks reached the model.",
            ])

    if len(report["runs"]) > 1:
        baseline, trial = report["runs"][:2]
        control = {row["id"]: row for row in baseline["cases"] if row["split"] == "tuning"}
        paired = [(control[row["id"]], row) for row in trial["cases"] if row["id"] in control]
        if paired:
            lines.extend([
                "", "## Paired tuning comparison", "",
                f"Compared {len(paired)} shared tuning cases. Baseline passed "
                f"{sum(before['pass'] is True for before, _ in paired)} and the lower cutoff passed "
                f"{sum(after['pass'] is True for _, after in paired)}. The held-out split was run at the baseline only.",
            ])
            changed = [
                (before, after) for before, after in paired
                if (before["actual_status"], before["outcome"]) != (after["actual_status"], after["outcome"])
            ]
            lines.append("")
            if changed:
                for before, after in changed:
                    lines.append(f"- **{before['id']}** · {before['actual_status']} / {before['outcome']} "
                                 f"→ {after['actual_status']} / {after['outcome']}.")
            else:
                lines.append("No response status or pass/fail outcome changed in the paired cases.")

    lines.extend([
        "", "## Limitations and recommendations", "",
        "- These small, synthetic, text-only PDFs test controlled policies. Wording variants share underlying facts, so they are correlated. Include larger PDFs, more documents, and repeated runs before generalizing.",
        "- Literal fact aliases and listed wrong-for-question values are independent of Ollama. They can miss valid paraphrases, negation, or extra unsupported claims, and count an out-of-scope value even if it is labeled correctly. Review flagged cases and audit automatic passes and failures.",
        "- Recall uses a separate search call before RAG thresholding, overlap removal, and context budgeting. A full retrieval hit can still fail at candidate selection, generation, or evidence verification.",
        "- For full-recall abstentions, measure which gold pages reach the prompt and record separate abstention reasons for excerpt selection and evidence verification before adjusting retrieval.",
        "- For multi-passage or conflicting questions, test per-fact evidence selection and stricter policy/date qualifiers. For genuine retrieval misses, test keyword matching alongside dense retrieval on the tuning split.",
        "- Keep the production configuration until larger tuning and held-out sets support a change.",
        "- Measurements come from one local sequential run per configuration. Latency reflects this host and Ollama's model-loading state, with a warm ingestion step and no dedicated warm-up.",
        "", "## Reproduce", "",
        "Run these commands from the workspace root with Ollama running and the two local models installed.", "",
        "```powershell",
        "docker compose up -d --wait db",
        "& .\\backend\\.venv\\Scripts\\python.exe -m evaluation.run --compare --output evaluation/reports",
        "```",
        "",
        "The runner creates a fresh local database with a unique name, migrates it, and starts its own loopback API. It leaves the evaluation database available for inspection.",
        "",
    ])
    return "\n".join(lines)


def write_reports(output, report):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for run in report["runs"]:
        rows = run["cases"]
        run["summary"] = summarize(rows)
        run["by_split"] = grouped(rows, "split")
        run["by_split_and_category"] = {
            split: grouped([row for row in rows if row["split"] == split], "category")
            for split in run["by_split"]
        }
    report["metric_definitions"] = METRIC_DEFINITIONS
    (output / "results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    rows = [
        {"configuration": run["name"], **row}
        for run in report["runs"] for row in run["cases"]
    ]
    if rows:
        with (output / "cases.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            for row in rows:
                writer.writerow({
                    key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                    for key, value in row.items()
                })
    (output / "summary.md").write_text(markdown(report), encoding="utf-8")

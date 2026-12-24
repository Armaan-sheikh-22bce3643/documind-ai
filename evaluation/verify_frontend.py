"""Exercise document intelligence in Chrome against an isolated local database."""

import argparse
import csv
import json
import subprocess
from pathlib import Path

import pymupdf

from .local import ROOT, make_pdf, prepare_database, run_api
from .run import BASELINE
from .verify_workflow import POLICY_A, POLICY_B


def verify_report_files(output: Path, results: dict) -> None:
    for workflow in ("Analysis", "Comparison"):
        files = {item["format"]: item for item in results["exports"] if item["workflow"] == workflow}
        data = json.loads((output / files["json"]["filename"]).read_text(encoding="utf-8"))
        expected = [(item["finding_id"], str(citation["page_number"]), citation["quote"])
                    for item in data["findings"] for citation in item["citations"]]
        with (output / files["csv"]["filename"]).open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert [(row["finding_id"], row["source_page"], row["source_quotation"]) for row in rows] == expected
        files["csv"]["citation_rows"] = len(rows)
        files["json"]["findings"] = len(data["findings"])
        with pymupdf.open(output / files["pdf"]["filename"]) as report:
            files["pdf"]["pages"] = len(report)
            flags = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
            text = " ".join(" ".join(page.get_text(flags=flags).split()) for page in report)
            assert "DocuMind AI" in text
            expected_text = "14 calendar days" if workflow == "Analysis" else "20 paid annual leave days"
            assert expected_text in text
            assert all(f"Page {page.number + 1} of {len(report)}" in page.get_text() for page in report)
            for page in report:
                page.get_pixmap().save(output / f"{workflow.lower()}-pdf-page-{page.number + 1}.png")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for synthetic browser artifacts")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    for side, pages in (("A", POLICY_A), ("B", POLICY_B)):
        (output / f"Synthetic Policy {side}.pdf").write_bytes(make_pdf(pages))
    database = prepare_database()
    with run_api(database, BASELINE) as base:
        subprocess.run(["node", "tests/live-workflows.mjs", base, str(output)], cwd=ROOT / "frontend", check=True)
    results = json.loads((output / "browser-results.json").read_text(encoding="utf-8"))
    results["isolated_database"] = database.database
    verify_report_files(output, results)
    (output / "verification.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()

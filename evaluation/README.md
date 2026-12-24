# DocuMind AI RAG evaluation

The benchmark uses independent synthetic ground truth, the existing FastAPI endpoints, local Ollama, and PostgreSQL with pgvector. It leaves the running application and its document library alone.

## Run locally

Run from the workspace root in PowerShell. Use the existing Python 3.14.3 virtual environment, local PostgreSQL credentials, and installed Ollama models `qwen2.5:1.5b` and `embeddinggemma`.

```powershell
docker compose up -d --wait db
& .\backend\.venv\Scripts\python.exe -m evaluation.run --compare --output evaluation/reports
```

Omit `--compare` to run just the baseline. With it enabled, the runner tests a 0.35 minimum similarity on the tuning split only. The baseline uses K=5, a 0.45 cutoff, and a 4,800-character context budget. The comparison changes only the cutoff. For a separate report, pass a new `--output` directory. Existing files named `results.json`, `cases.csv`, or `summary.md` in that output directory are replaced.

The runner requires a local PostgreSQL role with permission to create a database and install the vector extension. It creates a new `documind_eval_<id>` database on every run, applies the existing migration, generates one PDF per corpus entry with PyMuPDF, and uploads them through an isolated FastAPI instance. The API binds an ephemeral loopback port and runs one question at a time. The new database is retained for inspection. Existing databases, records, and Docker volumes are untouched.

## Dataset

- `data/documents.json` defines eight fictional PDFs with 26 pages of source text. The runner makes the PDFs in memory using these page boundaries.
- `data/cases.json` defines 57 questions across direct, paraphrase, typo, multi-passage, conflicting-document, scoped, unanswerable, and prompt-injection categories. It records aliases for required facts, gold document/page pairs, known wrong values or injection canaries, and expected statuses. Scoped abstention cases name the scope but have no gold citation.
- The tuning split has eight questions, one per category. The held-out split has 48 scored questions and one ambiguous conflict case for manual review. Tuning questions use Ember materials. Held-out questions use the other organizations. Both splits run against the same synthetic library so global retrieval still sees distractors.
- Variant groups pair direct, paraphrased, and misspelled forms that target the same fact. Some variants also change the scope, so comparisons should account for scope as well as wording.

## Scoring and artifacts

`results.json` includes each case, the run settings and model digests, dataset hashes, and aggregate metrics. `cases.csv` contains one row per question and configuration, with structured fields encoded as JSON. `summary.md` records definitions, denominators, timings, failure signals, limitations, and recommendations. Reports are updated as cases finish. A run interrupted before completion will have `complete: false` in JSON.

The scorer checks token-normalized fact aliases and explicit contradictions authored independently of the model. Citation scoring requires the exact expected document/page set plus valid markers and source text. End-to-end results require both facts and citations for answerable cases, or clear abstention for unanswerable cases. Recall@K uses a separate call to `/api/search` with the same query, document scope, and K. It measures ranked gold pages before RAG filtering, rather than model-visible context. RAG latency excludes that probe, database setup, and PDF ingestion.

The unsupported-answer rate is a rubric-based estimate. It flags answers to unanswerable cases, answers with zero matched gold facts, and listed contradictions. Partial answers without a listed contradiction still fail answer accuracy. The rubric can miss additional unsupported claims, and authentic citations do not establish factual correctness. Ambiguous cases are excluded from automatic correctness denominators and identified for review.

## Run checks

```powershell
& .\backend\.venv\Scripts\python.exe -m pytest -q evaluation/tests

Push-Location backend
$env:DOCUMIND_TEST_DATABASE = '1'
& .\.venv\Scripts\python.exe -m pytest -q
Pop-Location

Push-Location frontend
npm.cmd run build
Pop-Location
```

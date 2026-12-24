# Document comparison workflows

Phase 7.1 adds a synchronous comparison API for two uploaded PDFs. The server plans the operation order and invokes the tools. Ollama proposes structured facts from selected prose. The workflow compares facts and verifies the citations against stored chunks before saving results.

## API

| Method and path | Result |
|---|---|
| POST /api/workflows/compare | Runs a comparison and returns the persisted execution with HTTP 201. An execution failure is recorded with status `failed` and safe error details. |
| GET /api/workflows?limit=20&offset=0 | Lists recent executions first. Limit accepts 1–100. |
| GET /api/workflows/{workflow_id} | Returns one execution or HTTP 404. |

The comparison request body uses two distinct uploaded document IDs.

~~~json
{
  "document_a_id": "11111111-1111-4111-8111-111111111111",
  "document_b_id": "22222222-2222-4222-8222-222222222222"
}
~~~

An execution includes IDs, status, timestamps, duration, step timings and errors, and its result or safe failure detail. Results contain coverage and findings. Here is one finding within `result.findings`.

~~~json
{
  "finding_type": "changed",
  "topic": "Annual leave entitlement",
  "document_a_passage": "Employees receive 20 paid annual leave days per year.",
  "document_b_passage": "Employees receive 24 paid annual leave days per year.",
  "explanation": "The cited clauses state different numerical values with otherwise matching wording.",
  "document_a_citations": [
    {
      "chunk_id": "33333333-3333-4333-8333-333333333333",
      "document_id": "11111111-1111-4111-8111-111111111111",
      "filename": "policy-a.pdf",
      "page_number": 1,
      "quote": "Annual leave entitlement: Employees receive 20 paid annual leave days per year."
    }
  ],
  "document_b_citations": [
    {
      "chunk_id": "44444444-4444-4444-8444-444444444444",
      "document_id": "22222222-2222-4222-8222-222222222222",
      "filename": "policy-b.pdf",
      "page_number": 1,
      "quote": "Annual leave entitlement: Employees receive 24 paid annual leave days per year."
    }
  ],
  "verification_status": "verified"
}
~~~

## Tool plan

| Tool | Validated input | Output |
|---|---|---|
| `document_metadata` | Selected document UUIDs | References with filename and indexed page and chunk counts |
| `retrieve_chunks` | Selected document UUID, bounded query and count | Ranked chunk indices for larger documents |
| `read_passages` | Selected UUID and optional ranked indices | Whole stored passages with chunk IDs, pages, and coverage |
| `extract_facts` | Scope-checked `ReadResult` for a single document | Facts with exact quotations and notes on incomplete extraction |
| `compare_facts` | Two scoped fact collections | Draft findings and coverage limits |
| `verify_citations` | Draft findings and original scoped passage snapshots | Findings with checked document, filename, chunk, page, and exact quote |

Document A and B establish comparison direction. A finding labeled added or removed describes an explicit heading present in one fully inspected section inventory and absent from the other labeled inventory. Partial inventories, pages without stored text, and unmatched prose yield uncertain findings. A verified numerical difference requires matching clause text apart from its numbers. Possible contradictions stay uncertain. The workflow checks textual provenance. Policy interpretation and chronology require additional evidence.

One comparison runs at a time per API process. An additional request receives HTTP 503 while the slot is occupied. A run has a 100-second deadline and at most seven steps. Each document contributes up to 12 whole chunks and 6,400 characters. Each evidence prompt is capped at 3,200 serialized characters, with at most three prose batches per document and one malformed-response retry across the workflow. Findings are capped at 32.

## Persistence and verification

`002_workflows.sql` adds execution storage, directional document foreign keys, status constraints, and indexes. Checkpoints retain safe step metadata. A completed result or failed outcome is written transactionally. Reads finalize expired running records as `interrupted` after a 115-second lease. A new POST starts another execution.

Use the workspace root in PowerShell with PostgreSQL and Ollama running.

~~~powershell
Push-Location backend
& .\.venv\Scripts\python.exe -m app.migrate
Pop-Location

& .\backend\.venv\Scripts\python.exe -m evaluation.verify_workflow --output evaluation/reports/phase71-repeat.json
~~~

The verification command creates an isolated database, uploads synthetic policies through the existing API, and checks the comparison against predeclared changes and page citations. Choose a fresh output path for each run.

## Single-document analysis

Send `POST /api/workflows/analyze` with an uploaded document UUID and one to five distinct operations.

~~~json
{
  "document_id": "11111111-1111-4111-8111-111111111111",
  "operations": ["obligations", "deadlines", "financial_requirements", "risk_indicators", "responsibilities"]
}
~~~

The server returns HTTP 201 once it records the outcome. Read `status` for `completed`, `partial`, or `failed`. Fetch the same execution with `GET /api/workflows/{workflow_id}`, or list executions with `GET /api/workflows`. Missing documents return HTTP 404, invalid selections return 422, and an occupied workflow slot or unavailable database returns 503. The comparison payload retains its existing fields.

This response excerpt shows an unresolved deadline with its source citation.

~~~json
{
  "workflow_id": "22222222-2222-4222-8222-222222222222",
  "workflow_type": "analyze",
  "status": "completed",
  "document_id": "11111111-1111-4111-8111-111111111111",
  "operations": ["deadlines"],
  "duration_ms": 12,
  "error": null,
  "result": {
    "partial": false,
    "coverage": {
      "document": {
        "document_id": "11111111-1111-4111-8111-111111111111",
        "filename": "policy.pdf",
        "page_count": 1,
        "chunk_count": 1
      },
      "inspected_chunks": 1,
      "inspected_pages": [1],
      "complete": true
    },
    "findings": [
      {
        "operation": "deadlines",
        "kind": "unresolved",
        "deadline_text": "promptly",
        "calendar_date": null,
        "verification_status": "needs_review",
        "evidence": [
          {
            "chunk_id": "33333333-3333-4333-8333-333333333333",
            "document_id": "11111111-1111-4111-8111-111111111111",
            "filename": "policy.pdf",
            "page_number": 1,
            "quote": "Incident reports must be submitted promptly."
          }
        ]
      }
    ]
  }
}
~~~

The complete response also includes timestamps, per-step durations in `steps`, the selected operations in `result.operations`, model request and rejected candidate counts, limitations, and full finding fields.

| Operation | Grounded output |
|---|---|
| `obligations` | Required action, named actor when present, and literal conditions, deliverables, dependencies, and completion language when recognized |
| `responsibilities` | Required action with an explicitly stated party |
| `deadlines` | Explicit dates, relative durations, recurring timing, and unresolved timing. Relative dates keep the original wording and any reference event |
| `financial_requirements` | Contract values, payment terms, reimbursement limits, penalties, fees, and thresholds with original amounts, currencies, and quoted conditions |
| `risk_indicators` | Stated penalties, conditional payments, and liability clauses. Ambiguous timing or actors, contradictory wording, and differing values across closely matching clauses require human review |

The existing workflow runner reads stored chunks in order, extracts findings, and validates the citation ID, document ID, filename, page, quotation, and extracted values. Local Ollama can suggest exact obligation wording. Model-assisted imperatives require review and keep the actor unset. The `basis` field distinguishes stated risk terms from interpretations. A verified citation establishes the source wording. Applicability, scope, and interpretation still require judgment. The workflow preserves relative durations without deriving calendar dates.

Analysis and comparison share one execution slot per API process. Analysis reads up to 12 whole chunks or 6,400 characters and returns up to 60 findings. It reports partial coverage for omitted passages, unmatched boundary fragments, or incomplete model processing. Up to three model batches run sequentially, with one additional retry for malformed output. The environment variables below configure the analysis budget.

| Environment variable | Default | Allowed range |
|---|---:|---:|
| `ANALYSIS_MAX_STEPS` | 5 | 1–7 |
| `ANALYSIS_MAX_CONTEXT_CHARS` | 3,200 | 512–4,800 |
| `ANALYSIS_TIMEOUT_SECONDS` | 100 | Greater than 0, up to 100 |
| `ANALYSIS_MODEL_TIMEOUT_SECONDS` | 20 | Greater than 0, up to 25 |

Migration `003_analysis_workflows.sql` extends `workflow_executions` with a document foreign key and selected operations. It uses the existing checkpoint, lease, and result storage. A partial execution retains verified findings and explains its limitations. A failed execution records the safe error and completed checkpoints.

### Restart and verification

From the workspace root, stop the previous backend in its own terminal with Ctrl+C. Start PostgreSQL if needed, run the migration, and start FastAPI. Ollama should be running locally with `qwen2.5:1.5b` and `embeddinggemma` available.

~~~powershell
docker compose up -d --wait db
Set-Location backend
& .\.venv\Scripts\python.exe -m app.migrate
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
~~~

From the workspace root in another terminal, reproduce the live benchmark with a fresh report name. The runner starts a temporary API with an isolated evaluation database, generates and uploads the three synthetic PDFs, and verifies workflow listing and retrieval.

~~~powershell
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_analysis --output evaluation/reports/phase72-analysis-repeat.json
~~~

The scorer matches each returned finding against one predeclared item using operation, expected fields, and exact source pages. Precision divides matches by returned findings. Recall divides matches by expected findings. Citation accuracy checks each cited document, filename, page, and quotation against the original synthetic text. Deadline and numerical accuracy each report matches among the applicable expected findings. Ollama memory is a model-residency snapshot, and elapsed time covers each analysis POST.

## Download workflow reports

Use `GET /api/workflows/{workflow_id}/export?format=pdf`, or set `format` to `csv` or `json`. Use the workflow ID from a comparison or analysis response or from the workflow list.

~~~powershell
$workflowId = "22222222-2222-4222-8222-222222222222"
curl.exe --fail --remote-name --remote-header-name "http://127.0.0.1:8001/api/workflows/$workflowId/export?format=pdf"
~~~

The route downloads a file generated in memory from the persisted result. Completed and partial executions are exportable, including results with zero findings. Reports flag partial results or incomplete document coverage separately from the execution status. An unknown workflow returns HTTP 404, a workflow without an exportable result returns 409, and a missing or unsupported format returns 422.

- PDF uses the existing PyMuPDF Lite dependency. It includes a summary, document metadata and coverage, findings with page-level quotations, and numbered pages. Comparison evidence appears in two columns that continue across pages. Analysis shows the selected operations and labels interpreted risks for review.
- CSV uses UTF-8 with a byte-order mark and one row per citation. Rows share a finding ID when they describe the same finding. Cells that could be interpreted as spreadsheet formulas receive a protective apostrophe. A report with no findings contains a metadata-only row.
- JSON uses `report_schema_version: 1` and includes the exact persisted quotations, citation IDs and document roles, coverage, findings, limitations, and execution timings. Find the execution state in `workflow.status` and the coverage or partial-result flag in `partial`.

Finding IDs are stable within a saved workflow across exports. Exporting reads the persisted result and does not require Ollama. Restart the backend to register the route. The export uses the existing workflow tables and dependency versions.

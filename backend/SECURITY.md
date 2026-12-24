# Local security and reliability

DocuMind AI is a single-user portfolio application for a trusted local machine. A process that can reach its loopback API can read the library, workflow history, and reports. Keep FastAPI, Vite, PostgreSQL, and Ollama on loopback. Keep the ports off tunnels, router forwards, and shared reverse proxies. The checked workspace listened on `127.0.0.1` at ports 8001, 5173, 55432, and 11434.

Vite proxies `/api` to a local FastAPI target with CORS disabled. FastAPI checks the Host header and rejects cross-site browser API requests. Both services send `X-Frame-Options: DENY`. Ollama accepts only a local endpoint in application configuration. PostgreSQL Compose binds the published port to loopback and requires a local password. Keep a unique password in the local `.env`, and avoid placing secrets in `VITE_*` variables, which are exposed to the browser build.

In [Dockerized mode](../docs/DEPLOYMENT.md#dockerized-local-application), NGINX is the only published service and publishes on loopback. The overlay narrows trusted browser authorities and origins to the configured frontend port. It permits `127.0.0.1:8001` for internal health probes. The backend accepts the specific Docker Desktop hostname `host.docker.internal` for Ollama when container mode enables it. Keep the native Ollama listener on loopback.

## Audit findings

| Severity | Finding | Evidence and disposition |
|---|---|---|
| Medium | Unauthenticated API lacked browser-origin and Host checks | Confirmed missing controls. Loopback was already configured. The API now validates Host, Origin, and browser fetch metadata; Vite uses a loopback-only proxy. |
| Medium | Small JSON routes, PDF expansion, upstream output, and parallel inference could consume disproportionate resources | Confirmed missing limits. The API now restricts body size, page count, extracted text, chunk count, model bytes, generated text, and concurrent work. Native parser exhaustion remains possible. |
| Medium | Validation responses echoed submitted values | Confirmed FastAPI default behavior. Response errors retain field locations and error types while omitting submitted values and exception context. Unexpected failures return a generic message. |
| Medium | Local pip 25.3 had five unique advisories | Confirmed by pip-audit. These concerned package installation, outside the application’s runtime request path. Upgraded the virtual environment’s pip to 26.3.1 and reran the audit. |
| Medium | Authentic document text can contain instructions or misleading claims | Existing RAG and workflow prompts treat content as data. The common evidence checks reject recognized instruction-like quotes and unknown citations. Model suggestions cannot dispatch tools. Novel or indirect instructions remain a risk. |
| Low | Generated reports and local data could be included in a future repository | Added ignore rules for PDFs, evaluation reports, keys, model files, and common local data. Existing tracked files would still require review before publishing. This workspace had no Git metadata available to check tracking. |
| Review only | SQL injection, HTML injection, filesystem path traversal, CSV injection | Reviewed parameter binding, React text rendering, escaped report markup, display-only upload filenames, UUID-derived download names, and spreadsheet formula guards. No confirmed application defect in these reviewed paths. |

SQLAlchemy uses bound parameters for submitted values. Dynamic SQL parts are application constants, and migrations are checked-in SQL. Upload bytes are read directly from the multipart stream. Temporary spill files are managed by Starlette and closed on completion or cancellation. The original PDF is discarded after processing. Uploading the same PDF again intentionally creates another independent library record. Existing workflow records and document IDs remain stable.

## Limits and logging

- A single processing slot covers chat, semantic search, RAG, ingestion, and both workflow routes. A separate slot admits one report export. Pickup is immediate, with HTTP 503 and `Retry-After` when a slot is occupied. These limits apply per API process. Run one worker for the local demo.
- Small mutation bodies are limited to 16 KiB and ten seconds of body reads. PDF body reads have a 30-second budget and a configurable byte ceiling. Defaults are 10 MiB per upload, 200 pages, 300,000 extracted characters, and 512 chunks. Set `MAX_PDF_UPLOAD_BYTES`, `MAX_PDF_PAGES`, `MAX_PDF_TEXT_CHARS`, or `MAX_PDF_CHUNKS` in the backend process environment. Allowed upper bounds are 50 MiB, 1,000 pages, 1,000,000 characters, and 1,024 chunks. Size or extraction-limit rejections occur before embedding or persistence.
- Ollama responses are read incrementally with a 512 KiB ceiling and a 16,000-character ceiling for generated text. Chat generation requests cap output at 768 tokens. Workflows retain their existing 100-second maximum and stale-run expiry. Embedding an upload and answering a RAG request each have a 600-second operation budget. Export checks apply a 2 MiB input projection limit and an 8 MiB output limit.
- PostgreSQL connections use a four-connection pool, a five-second acquisition timeout, and a five-second statement timeout. The API keeps existing transactional ingestion and workflow checkpoints.
- API responses carry a server-generated `X-Request-ID`. Application logs use route templates, status, duration, and a safe error category. Workflow logs also record the workflow UUID and execution status. Start Uvicorn with `--no-access-log` to keep raw paths and query strings out of server access logs. The synthetic RAG trace entry point remains opt-in and can contain document text when enabled.

The PDF parser still runs inside the API process. Byte, page, and text limits cannot bound every native parser allocation or interrupt a page currently being decoded. A malformed or unusually expensive PDF can still crash or stall that process. Use trusted, synthetic PDFs for the demo. A large library can also make full document listing or history reads expensive even with database and API limits. The Bootstrap PostgreSQL login can administer the local demo database.

## Dependency coverage

`npm audit` and the post-upgrade `pip-audit` reported zero known package advisories. `pip check` passed. Python stayed on 3.14.3. The running database was PostgreSQL 17.12 in `pgvector/pgvector:pg17-bookworm`, and the application used Ollama 0.40.17 and PyMuPDF Lite 2.1. These checks do not cover all native libraries, Docker image layers, or application-level issues. FastAPI’s standard Swagger page loads CDN assets. Use `/openapi.json` for the local schema when offline.

References [pip release notes](https://pip.pypa.io/en/latest/news/#v26-3-1), [PostgreSQL 17 security notices](https://www.postgresql.org/support/security/17/), [MuPDF security notices](https://mupdf.com/releases/cve), and [Ollama security policy](https://github.com/ollama/ollama/security/policy).

## Start and verify

Run from the workspace root with local PostgreSQL and Ollama running.

~~~powershell
Set-Location backend
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1 --limit-concurrency 24 --no-access-log --no-proxy-headers
~~~

Start the frontend with `npm.cmd run dev` from `frontend`. Install-time tools can be brought up to the audited version using `python -m pip install --upgrade pip==26.3.1` inside the project virtual environment. The application requires no database migration for this phase.

Run the live reliability and regression checks from the workspace root using fresh output paths. These commands use synthetic uploads and isolated databases.

~~~powershell
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_reliability --output evaluation/reports/phase91-live-repeat.json
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_analysis --output evaluation/reports/phase91-analysis-repeat.json
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_workflow --output evaluation/reports/phase91-comparison-repeat.json
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 regression --profiles quotes_verified --output evaluation/reports/phase91-rag-repeat
~~~

## Shared or public deployment prerequisites

Before serving other users, add authentication, per-document and per-workflow authorization, tenant isolation across retrieval and exports, HTTPS, and a least-privilege database role. Isolate PDF parsing in a restricted worker with enforceable CPU, memory, file, network, and wall-clock budgets. Add tenant quotas, retention and deletion controls, safe monitoring, backup and recovery procedures, and infrastructure and dependency scanning. Keep PostgreSQL and Ollama on private interfaces and expose only the authenticated application gateway.

## Phase 9.1 verification

| Check | Before | Final |
|---|---:|---:|
| Independent extraction regressions | 7 of 16 | 16 of 16 |
| Original analysis benchmark findings | 40 of 40 | 40 of 40 |
| Original comparison benchmark findings | 6 of 6 | 6 of 6 |
| Held-out RAG cases passing | 40 of 48 graded | 39 of 48 graded |
| Held-out RAG abstention cases passing | 7 of 7 | 7 of 7 |

The final RAG run had one extra citation on the otherwise correct Orchid incident-report deadline answer (`P05`). One case remained designated for manual review. An intermediate prompt experiment scored 36 of 48 and abstained correctly on only four of seven cases. The original wording was restored, and the stricter server-side validation remained in place.

The independent live check verified three financial facts, the named-versus-ambiguous responsibility distinction, and exclusion of both paid and unpaid leave benefits. It also exercised rejected uploads, cross-site rejection, concurrent requests, report downloads, and recovery after deliberately unavailable local model and database endpoints. Reports are stored in `evaluation/reports/phase91-rag-final/`, `phase91-analysis.json`, `phase91-comparison.json`, and `phase91-live-final.json`.

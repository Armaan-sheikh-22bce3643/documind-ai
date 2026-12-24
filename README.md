# DocuMind AI

DocuMind AI is a self-hosted AI document intelligence platform. It indexes PDFs in a persistent library, answers questions with page-level evidence, and turns document analyses and comparisons into downloadable reports. Inference runs locally through Ollama.

![DocuMind AI dashboard showing two fictional policies, indexed pages and saved workflows](docs/assets/dashboard.png)

## The problem

A policy change can affect entitlements, deadlines, and responsibilities across several pages. Finding the relevant text is only part of the job. A reviewer also needs to check the original passage, see what changed between versions, and share a reproducible record of the review.

## Key features

- **Persistent document library** with page-aware PDF indexing and semantic search.
- **Grounded AI Assistant** with configurable retrieval profiles, validated source quotations and page citations, and abstention when available evidence fails validation.
- **Repeatable document workflows** for obligations, deadlines, financial requirements, responsibilities, and risk indicators, plus side-by-side document comparisons.
- **Auditable history and reports** with saved results and PDF, CSV, and JSON exports generated from those results.
- **Local inference and reproducible evaluation** with synthetic datasets, a separate holdout, deterministic CI, and live benchmarks.

## Architecture

```mermaid
flowchart LR
    Browser["User browser"]
    subgraph Docker["Docker Desktop application"]
        Nginx["NGINX · static files and API proxy"]
        React["React SPA"]
        API["FastAPI"]
        DB[("PostgreSQL + pgvector")]
        Nginx -->|serves| React
        Nginx -->|proxies /api| API
        API --> DB
    end
    subgraph Host["Host machine"]
        Ollama["Native Ollama"]
        Generate["qwen2.5:1.5b"]
        Embed["embeddinggemma"]
        Ollama --> Generate
        Ollama --> Embed
    end
    Browser -->|loopback HTTP| Nginx
    API -->|host.docker.internal| Ollama
```

Workflow orchestration is bounded and sequential. Each comparison or analysis request runs a defined set of steps with limits, verifies evidence, and records its outcome. See the [ingestion, RAG, and workflow diagrams](docs/ARCHITECTURE.md).

## Technology stack

React, Vite, Tailwind CSS and NGINX for the UI. Python 3.14.3, FastAPI, PyMuPDF Lite and SQLAlchemy for the API and PDF processing. PostgreSQL 17 and pgvector store documents, 768-dimensional embeddings, and workflow results. Docker Compose runs the local stack.

## Quick start

The Dockerized setup was verified on **Windows x86-64** with [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) using Linux containers and [native Ollama](https://ollama.com/download/windows) on loopback. Start both applications, then run from the workspace root in PowerShell.

```powershell
ollama pull qwen2.5:1.5b
ollama pull embeddinggemma
ollama list
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
```

Set a unique local `POSTGRES_PASSWORD` in a newly created `.env`. Keep the original credentials for an initialized volume. If switching from native mode, stop the existing FastAPI and Vite processes and back up the database first.

```powershell
$stack = @('-f','compose.yaml','-f','compose.app.yaml')
docker compose @stack config --quiet
docker compose @stack build backend frontend
docker compose @stack up -d --no-build --wait --wait-timeout 180
curl.exe --fail http://127.0.0.1:8080/api/health
```

Open **http://127.0.0.1:8080**. Stop the stack with `docker compose @stack stop` to keep its PostgreSQL volume. Docker Desktop must be able to reach native Ollama through `host.docker.internal`. See the [deployment guide](docs/DEPLOYMENT.md) for connectivity checks, backup and restore, and native development on ports 5173 and 8001.

## Example workflow

Upload two fictional employee policies. Ask Policy A how many paid annual leave days employees receive, then expand the page 1 citation. Run an analysis to review obligations and deadlines. Compare A → B to see the entitlement change from 20 to 24 days and review a potential weekend-work contradiction. Reopen the saved comparison from Workflow History and export its PDF report. The [demo guide](docs/DEMO.md) includes reusable fixtures and a recording sequence.

## Evaluation and performance

With the `quotes_verified` profile, the independent synthetic holdout passed **13/17** graded cases end to end. The subsequent safety regression run scored **39/48**, down from **40/48** on the same regression set. Factual answer accuracy remained **34/41** and expected abstentions remained **7/7**. A saved Docker verification measured **22.17 s** for a fresh-volume startup with prebuilt images. See the [evaluation and performance report](docs/EVALUATION.md) for denominators, failure cases, latency, and measurement conditions.

## Testing and CI

Local verification covers 199 backend tests including PostgreSQL integration, 15 deterministic evaluation tests, and six browser tests with mocked API responses. GitHub Actions is configured for these checks, image builds and smoke checks, dependency audits, and secret scanning. Hosted execution awaits publication. [CI and reproduction commands](CI.md)

## Security boundary and limitations

The application is designed for one trusted user on a local machine. The application overlay exposes only the loopback frontend. PostgreSQL persists extracted document text, embeddings, and workflow findings locally. Treat that data and exported reports as sensitive. The application has no authentication, OCR, or public hosting configuration. A small model can miss evidence, over-abstain, or return incomplete results. Review significant findings and their sources before acting. [Backend security boundary](backend/SECURITY.md)

## Additional documentation

- [Architecture and data flows](docs/ARCHITECTURE.md)
- [Deployment, native development, and database preservation](docs/DEPLOYMENT.md)
- [Demo, screenshots, and video script](docs/DEMO.md)
- [Evaluation and performance](docs/EVALUATION.md)
- [Workflow API and exports](backend/WORKFLOWS.md) · [Frontend workflows](frontend/WORKFLOWS.md)
- [Continuous integration](CI.md) · [Publication checklist](docs/PUBLISHING.md)

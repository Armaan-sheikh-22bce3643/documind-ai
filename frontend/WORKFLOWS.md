# Document intelligence frontend

| Route | Workspace |
|---|---|
| `/analysis` | Choose one PDF and one or more analysis operations |
| `/comparison` | Compare two distinct PDFs in A-to-B order |
| `/workflows` | Browse saved runs with status and type filters on the current page |
| `/workflows/:workflowId` | Reopen a saved result and download reports |

The frontend waits for the workflow POST to return and displays elapsed time while the request runs. Its 125-second timeout allows for the backend’s 100-second execution limit and final persistence. Check Workflow History after a timeout. Saved results use a GET request, and PDF, CSV, and JSON downloads use the report export endpoint.

The dashboard reads `GET /api/documents/stats` for uploaded documents and actual indexed pages and chunks. Recent workflow activity shows up to five records.

## Tests and local verification

The frontend browser tests use Playwright with installed Google Chrome and synthetic API fixtures. Set `DOCUMIND_TEST_BROWSER=msedge` to use Microsoft Edge.

~~~powershell
Set-Location frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
~~~

From the workspace root, with local PostgreSQL and Ollama active and the frontend already built:

~~~powershell
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_frontend --output evaluation/reports/phase8-repeat
~~~

Use a new output directory. The live check creates an isolated database and starts temporary API and frontend instances, uploads two synthetic PDFs in the browser, verifies saved findings and export contents, and records screenshots, report previews, sizes, and download times.

Restart an older FastAPI instance to load the report export and indexed statistics endpoints.

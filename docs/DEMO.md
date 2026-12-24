# Demo and recording guide

The demo uses two fictional employee policies. Both policies were written as test fixtures. Each has six pages and uses fictional credits for expenses. The public screenshots were captured from a clean local stack containing only these fixtures.

## Generate the sample PDFs

With the [native Python environment](DEPLOYMENT.md#native-development) installed, run this from the workspace root in PowerShell. The fixtures are defined in [the comparison verifier](../evaluation/verify_workflow.py). The output directory is ignored, so the public repository carries the fixture source and generation instructions.

```powershell
@'
from pathlib import Path
from evaluation.local import make_pdf
from evaluation.verify_workflow import POLICY_A, POLICY_B

out = Path(".ci-output/demo")
out.mkdir(parents=True, exist_ok=True)
for label, pages in (("A", POLICY_A), ("B", POLICY_B)):
    path = out / f"Synthetic Policy {label}.pdf"
    path.write_bytes(make_pdf(pages))
    print(path)
'@ | & .\backend\.venv\Scripts\python.exe -
```

## Walk through the scenario

1. Open **Documents** and upload both PDFs. Check that both appear in the library.
2. Open **AI Assistant**, scope to Policy A, and ask “How many paid annual leave days do employees receive per year?” The expected answer is **20 days**, with a source on page 1. Expand the quotation.
3. In **Document Analysis**, select Policy A and run Obligations, Deadlines, Financial requirements, and Risk indicators. Open the source for the **14 calendar days** reimbursement deadline on page 3. If the result is partial, point to the coverage notice. Available findings depend on evidence and processing budgets.
4. In **Document Comparison**, use A as the reference and B as the comparison. Inspect 20 → 24 annual leave days, 300 → 450 credits, and 14 → 10 calendar days. Weekend remote work is flagged as a possible contradiction. Compare both page 6 excerpts before interpreting it.
5. Open **Workflow History**, reopen the comparison, and download PDF. Open the report to show persisted findings and citations. CSV and JSON exports are also available.

## Desktop screenshots

[Dashboard](assets/dashboard.png) · [Document library](assets/library.png) · [Cited answer](assets/assistant.png) · [Analysis](assets/analysis.png) · [Comparison](assets/comparison.png) · [Workflow history](assets/history.png) · [Report export](assets/exports.png)

## Suggested 2½-minute recording

| Time | Show and say |
|---|---|
| 0:00–0:20 | Open the dashboard. Introduce a local document review tool for checking policy changes against the original text. |
| 0:20–0:40 | Upload the fictional policies and show the indexed pages in the library. |
| 0:40–1:00 | Ask Policy A about leave. Show the answer and expand its page 1 quotation. |
| 1:00–1:25 | Run analysis, showing the request state. Cut to the saved result if it takes a while, then show the deadline and its source. |
| 1:25–1:50 | Compare A → B. Show the entitlement change and explain the review flag on the weekend-work contradiction. |
| 1:50–2:10 | Reopen the comparison from history, export PDF, and scroll to a quoted passage. |
| 2:10–2:35 | Show the architecture diagram. Explain pgvector retrieval, local Ollama, and the distinction between deterministic tests and measured model accuracy. Mention the holdout result and the 40/48 → 39/48 regression. |

Record the application window without browser tabs, desktop notifications, or local paths. Start with a fresh synthetic-only project. The local [Docker verifier](DEPLOYMENT.md#verification-and-security) automates the walkthrough. To include the seven desktop screenshots from that verifier, set `DOCUMIND_PORTFOLIO_SCREENSHOTS=1` before running it against the fresh stack.

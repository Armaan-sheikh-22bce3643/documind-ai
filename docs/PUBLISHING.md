# Publication checklist

Proposed repository name **documind-ai**

Proposed description **Self-hosted AI document intelligence with cited PDF answers, document workflows, and reproducible local evaluation.**

Suggested topics `rag`, `ollama`, `pgvector`, `fastapi`, `react`, `docker-compose`, `document-intelligence`, `llm-evaluation`

Keep the repository private during the first review. Switch to public visibility only after confirming ownership, choosing a licensing approach, reviewing the staged files and screenshots, and verifying CI.

## What belongs in the repository

| Include | Keep local |
|---|---|
| Application source, migrations, requirements and locks, Docker/NGINX and Compose configuration, environment examples, CI, tests, synthetic evaluation datasets and generators, documentation, and seven reviewed screenshots under `docs/assets/` | Real environment files, documents, database dumps and volumes, model weights, IDE and browser caches, test and build output, installed dependencies, evaluation run artifacts, and `PORTFOLIO-NOTES.md` |

Only the environment templates belong in Git. The fixture generator writes fictional PDFs to an ignored directory. The evaluated metrics are transcribed into [the evaluation document](EVALUATION.md); raw reports remain available locally. Docker builds operate on backend and frontend contexts governed by their own allowlisted `.dockerignore` files.

## Ownership and redistribution

The workspace has no project LICENSE. Confirm that you have permission to publish all source and assets, including contributed code. The app serves its checked-in SVG mark and uses Lucide icons from the installed package. The screenshots are self-captured and use fictional fixtures. Models are downloaded separately and have their own terms. [Qwen model and license](https://ollama.com/library/qwen2.5:1.5b) · [Gemma terms](https://ai.google.dev/gemma/terms)

Review the dependencies and notices before distributing source or images. The pinned PyMuPDF Lite package identifies its terms as AGPL-3.0 or an Artifex commercial license. Psycopg identifies LGPL-3.0-only in the installed metadata. Confirm the applicable terms for how you intend to distribute the project and any built images. A license for your own source does not replace dependency terms. [PyMuPDF Lite 2.1 license metadata](https://pypi.org/project/pymupdf-lite/2.1/) · [Psycopg package](https://pypi.org/project/psycopg/)

For code you own, MIT is a short permissive option and Apache 2.0 provides an explicit patent grant. Review compatibility before choosing either for this stack. Keeping the repository private is also an option while you decide. [MIT](https://choosealicense.com/licenses/mit/) · [Apache 2.0](https://choosealicense.com/licenses/apache-2.0/)

## First local commit, after approval

1. Run `git status --short` and `git remote -v`. If this is a fresh workspace with no Git history and you have approved initialization, run `git init -b main`. If there is already a repository, preserve its history and inspect its status.
2. List publication candidates and inspect the staging dry run from the repository root.

   ```powershell
   git ls-files --others --exclude-standard
   git add --dry-run -- .github backend docs evaluation frontend scripts .env.example .gitignore CI.md README.md compose.yaml compose.app.yaml
   ```

3. Stage the reviewed paths after approval. If a license has been approved and created, stage that file as well.

   ```powershell
   git add -- .github backend docs evaluation frontend scripts .env.example .gitignore CI.md README.md compose.yaml compose.app.yaml
   git diff --cached --name-status
   git diff --cached --stat
   git diff --cached --check
   & .\backend\.venv\Scripts\python.exe scripts/ci_repository_check.py
   gitleaks git --staged --redact=100 --no-banner .
   ```

4. Inspect the staged changes and screenshots before committing. Resolve secret scan findings and rotate exposed credentials before sharing. Run the [local checks](../CI.md#run-equivalent-checks-locally). Once approved, create the first commit and scan the local history before adding a remote.

   ```powershell
   git commit -m "Prepare DocuMind AI portfolio release"
   gitleaks git --redact=100 --no-banner .
   ```

5. After approving publication, create the remote and push the reviewed commit. Verify the first real workflow run and configure branch protection using the [CI guide](../CI.md#after-the-repository-is-published).

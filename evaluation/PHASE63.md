# Phase 6.3 RAG diagnosis

The Phase 6.2 reports remain the reference for the original regression corpus. The development comparison uses its eight tuning questions and eight new Ridge diagnostic questions. The independent holdout consists of 18 new questions against five new synthetic documents. One ambiguous policy-version question is reserved for manual review. Gold facts, pages, aliases, and known contradictions use the Phase 6.2 scoring rules.

## Run the experiments

Use the workspace root in PowerShell with PostgreSQL and Ollama running. Each command requires a fresh output directory, creates its own evaluation database, uploads synthetic PDFs through the ordinary endpoint, and runs questions sequentially.

~~~powershell
docker compose up -d --wait db
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 development --profiles baseline passages passages_verified --output evaluation/reports/repeat63-development
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 development --profiles quotes_verified --output evaluation/reports/repeat63-quotes
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 decomposition --profiles quotes_verified --output evaluation/reports/repeat63-decomposition
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 holdout --profiles baseline quotes_verified --output evaluation/reports/repeat63-holdout
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 regression --profiles quotes_verified --output evaluation/reports/repeat63-regression
~~~

These profiles use the same installed Ollama models, top five results, similarity cutoff of 0.45, and 4,800-character source budget. The development variants exercise sentence selection with and without a verifier, and exact quotation selection with a simplified verifier. The decomposition study compares two compound questions with explicitly authored single-fact questions. It runs those questions through the ordinary API and reports their outcomes individually.

## Development tracing

The benchmark runs the separate loopback entry point `evaluation.trace_app:create_app`. The normal FastAPI entry point supplies no collector. Each JSONL record is a request-local trace with raw retrieval ranks, scores, filtering and context decisions, generation and validation outcomes, retries, final status, and timing. Retrieval time covers embedding and database search together. The runner enables content capture for its synthetic database only.

For a redacted development trace, set `DOCUMIND_TRACE_PATH` to a local output file and use the development entry point bound to `127.0.0.1`. Leave `DOCUMIND_TRACE_SYNTHETIC_CONTENT` unset. That mode stores document IDs, page numbers, scores, and stage metadata. The content switch adds the question, filenames, excerpts, and raw model text to the local trace.

Each failed case gets one observed failure-stage label. Gold-coverage diagnostics check the independently authored aliases, gold pages, exact source fragments, and known contradictions. A rerun with another model would be required to attribute residual failures to model capacity.

`RAG_PROFILE` selects the pipeline and `OLLAMA_MODEL` selects the generation model. The baseline profile is the default. Keep the trace entry point in local development and use the normal entry point for application traffic.

## Measured results

| Development profile | End-to-end | Answerable accuracy | Abstention | Unsupported among answers |
|---|---:|---:|---:|---:|
| Baseline | 5/16 | 1/12 | 4/4 | 0/1 |
| Passage IDs in one pass | 6/16 | 6/12 | 0/4 | 9/16 |
| Passage IDs with a verifier | 8/16 | 7/12 | 2/4 | 6/14 |
| Simplified quotes with a verifier | 10/16 | 6/12 | 4/4 | 1/8 |

The simplified quotes profile was selected on development cases before running the independent holdout. Splitting two development multi-fact questions into independently worded API calls left one result unchanged and recovered one of two facts from the other. The original wording of that second question still failed, and its radio-return detail still failed as a standalone question.

| Independent holdout metric | Baseline | Simplified quotes |
|---|---:|---:|
| Answer accuracy | 1/14 | 10/14 |
| Retrieval Recall@5 | 100% | 100% |
| Citation accuracy | 2/14 | 10/14 |
| Abstention accuracy | 3/3 | 3/3 |
| Unsupported among answers | 0/2 | 0/10 |
| End-to-end | 4/17 | 13/17 |
| Mean latency | 4.69 s | 3.66 s |
| Median latency | 4.18 s | 3.38 s |
| P95 latency | 15.22 s | 5.51 s |

The baseline development failures comprised six drafts that supplied gold quotes while declaring information missing, three cases of inadequate evidence selection, one citation or excerpt validation failure, and one verification rejection of a draft containing all gold facts. The independent baseline showed five contradictory selection abstentions, seven other evidence selection failures, and one verifier rejection of a draft containing all gold facts. None of these cases was assigned to retrieval or context preparation. The four simplified-quote holdout failures were rejected by the exact excerpt check.

The simplified profile recovered the Harbor multi-page locker and binoculars answer and the archived binoculars limit. Remaining failures included a paraphrase of the Opal standby-seat rule and an Atlas typo query that elicited text from the prompt example. The guards rejected those outputs.

The host had 16 logical processors, 15,286 MiB total physical RAM, about 943–948 MiB available during sampling, and about 222 GB free on the system drive. Ollama reported about 1.17 GB for the running 1.5B generator and 0.69 GB for the embedding model, with zero GPU allocations in the sample. The larger candidate was skipped with the available memory. Its listed weights are 1.9 GB before runtime allocations. [Qwen2.5 3B listing](https://ollama.com/library/qwen2.5:3b)

The benchmark uses small synthetic documents and one run per profile. The rubric can miss unsupported additions, and the prompt and output schema changed together. Latency includes local HTTP and tracing overhead. The 80% holdout goal was not reached.

## Original corpus regression and recommendation

The original Phase 6.2 holdout is now a regression set. The comparison uses the preserved Phase 6.2 results and a new run of the simplified-quote profile with the same model digests.

| Original corpus metric | Phase 6.2 | Simplified quotes |
|---|---:|---:|
| Answer accuracy | 4/41 | 34/41 |
| Retrieval Recall@5 | 100% | 100% |
| Citation accuracy | 5/41 | 35/41 |
| Abstention accuracy | 7/7 | 7/7 |
| Unsupported among answers | 1/7 | 3/39 |
| End-to-end | 10/48 | 40/48 |
| Mean latency | 5.47 s | 4.26 s |
| Median latency | 5.05 s | 3.64 s |
| P95 latency | 9.45 s | 8.41 s |

The unsupported-answer proportion fell while the number of rubric-flagged answers rose from one to three. Version handling remains a substantive issue. For example, two archived-policy answers included current-policy excerpts, and a current equipment-receipt question received excerpts that omitted the deadline.

Keep `RAG_PROFILE=baseline` as the general production default and use `RAG_PROFILE=quotes_verified` for a controlled pilot. Use `OLLAMA_MODEL=qwen2.5:1.5b`, `RAG_MIN_SIMILARITY=0.45`, `RAG_MAX_CONTEXT_CHARS=4800`, and the API's default K of five. Version-qualified questions and multi-fact answer completeness need further validation before broader rollout.

The original reports passed SHA-256 checks before and after this phase. The study ran 155 traced cases in total. The live checks uploaded synthetic PDFs and made scoped and unscoped RAG requests against separate evaluation databases. Backend regression tests passed 109 cases, evaluation tests passed 15 cases, and the frontend production build succeeded.

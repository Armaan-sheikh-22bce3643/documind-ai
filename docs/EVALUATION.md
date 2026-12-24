# Evaluation and performance

## What was measured

Live RAG runs used synthetic PDFs in a fresh local PostgreSQL database, Ollama 0.40.17, `qwen2.5:1.5b`, and `embeddinggemma`. The harness compares API responses and retrieval traces against expected facts, document/page pairs, citations, and abstentions. Ambiguous cases are kept for manual review. Routine CI uses deterministic fixtures to test the harness and application contracts. It does not measure live model quality.

| Dataset | Size and purpose |
|---|---|
| Original corpus | Eight PDFs and 57 questions. Eight tuning cases, 48 graded regression cases, and one manual-review case. |
| Development fixtures | 16 cases used to investigate evidence selection and tune profiles, combining selected original cases and additional synthetic fixtures. |
| Independent holdout | Five different PDFs and 18 questions. 17 graded and one marked for manual review. |
| Regression set | The 49-question evaluation split of the original corpus, with 48 graded cases. Used to detect changes over time. |
| Workflow benchmarks | Three synthetic analysis cases with 40 expected findings. Comparison uses a pair of structured policies with six expected findings and a separate two-document prose check. |

[Dataset definitions and reproduction](../evaluation/README.md) · [Development and holdout protocol](../evaluation/PHASE63.md)

## RAG results

| Saved run | Recall@5 | Correct answers | Correct citations | Correct abstentions | Unsupported emitted answers | End to end | Mean / median / p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Independent holdout, baseline | 100% | 1/14 | 2/14 | 3/3 | 0/2 | 4/17 | 4.69 / 4.18 / 15.22 s |
| Independent holdout, `quotes_verified` | 100% | 10/14 | 10/14 | 3/3 | 0/10 | 13/17 | 3.66 / 3.38 / 5.51 s |
| Regression reference, `quotes_verified` | 100% | 34/41 | 35/41 | 7/7 | 3/39 | 40/48 | 4.26 / 3.64 / 8.41 s |
| Phase 9.1 safety regression, `quotes_verified` | 100% | 34/41 | 34/41 | 7/7 | 3/39 | 39/48 | 4.91 / 4.15 / 10.83 s |

Recall@5 is the mean fraction of expected source pages found by a separate semantic-search probe for answerable cases, before RAG filters evidence. Answer accuracy requires all expected facts without a listed contradiction. Citation correctness requires the expected page set and checks source identity, markers, and quotation text. Abstention accuracy counts unanswerable questions correctly declined without citations. End-to-end grading requires either a correct abstention or both a correct factual answer and correct citations. The unsupported-answer check uses a finite rubric with expected and forbidden facts. Latency is client-observed RAG request time, excluding ingestion and the separate retrieval probe.

The safety regression lost one end-to-end pass, from **40/48 to 39/48**. The Orchid incident-report paraphrase (`P05`) included an extra citation while retaining the expected two-hour fact. An intermediate prompt experiment dropped to 36/48 and correctly abstained on 4/7 cases. The final run restored the original prompt and kept the stricter validation. The independent holdout still had four false abstentions with the verified-quote profile. Missing facts, wrong citations, and contradictory answers also appear in the regression reports. The original baseline scored 10/48 end to end on the same regression split. Lowering the threshold alone yielded 1/8 on the tuning subset, the same as baseline.

## Document workflows

- **Analysis.** The targeted extraction benchmark detected 40/40 expected findings with no extra findings under its rubric, matched 42/42 source citations, and got 9/9 deadlines and 11/11 numeric values correct. A separate synthetic analysis check reported ten findings and covered financial amounts, explicit and ambiguous roles, and leave exclusions. Formulaic synthetic documents and known labels limit what these checks establish. General document understanding, accuracy on arbitrary contracts, and completeness of risk reviews remain unmeasured.
- **Comparison.** The structured pair recovered all six expected findings, returned ten correct citations, and left the unchanged section out. The prose fallback detected the expected numeric change in one additional pair. Recorded backend processing took 107 ms on the structured pair and 5.10 s on the prose pair. Review flags still apply to possible contradictions.

Saved evidence under `evaluation/reports/` includes the original `results.json`, `phase63-development/results.json`, `phase63-holdout/results.json`, `phase63-regression/results.json`, `phase91-rag/results.json`, `phase91-rag-final/results.json`, `phase91-analysis.json`, `phase91-comparison.json`, and `phase91-live-final.json`.

## Local Docker performance

These are historical measurements from a Windows x86-64 machine using Docker Desktop Linux containers and native Ollama on CPU. The memory record shows a 7.225 GiB Docker memory limit. The saved run does not record the CPU model or host RAM. Times reflect a small synthetic pair of six-page documents with one chunk per page.

| Infrastructure measure | Observed |
|---|---:|
| Local image sizes | Backend 95.33 MB, frontend 26.17 MB, PostgreSQL 164.14 MB (decimal MB from Docker's image size fields) |
| Initial image build / cached rebuild | 54.88 s / 6.58 s |
| Start with fresh volume and prebuilt images / restart | 22.17 s / 24.69 s |
| Sampled container memory | Backend 88.19 MiB, frontend 2.367 MiB, PostgreSQL 40.26 MiB |
| Browser-observed workflow requests | Partial analysis 20.324 s, completed comparison 0.185 s, cited RAG answer 6.402 s |

The container memory values are a single sample. They exclude native Ollama and Docker Desktop overhead.

| Export | Analysis | Comparison |
|---|---:|---:|
| PDF | 729 ms / 74,040 bytes | 361 ms / 78,089 bytes |
| CSV | 279 ms / 2,967 bytes | 317 ms / 5,801 bytes |
| JSON | 659 ms / 6,222 bytes | 257 ms / 8,735 bytes |

Export times are browser click-to-download/save observations for saved workflow results. These timings include local request and file handling and vary with document content, model state, hardware, and the number of findings. Evidence files are `phase92-infrastructure.json`, `phase92-runtime.json`, and `phase92-docker/browser-results.json` in the local reports directory.

The compact generation model is usable for a local demo, but its evidence selection, paraphrase handling, and reasoning over several passages are imperfect. Citation verification, abstention, and human review help manage those limits.

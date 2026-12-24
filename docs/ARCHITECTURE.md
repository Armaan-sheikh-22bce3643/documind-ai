# Architecture

The [system diagram](../README.md#architecture) shows the Docker Desktop layout. The browser executes the served React SPA and sends same-origin `/api` requests through NGINX to FastAPI. PostgreSQL is on the Compose network. The migration service must complete before FastAPI becomes healthy. FastAPI uses native Ollama for generation and embeddings. In [native development](DEPLOYMENT.md#native-development), Vite and FastAPI run on the host and the base Compose file binds PostgreSQL to loopback.

## Document ingestion

```mermaid
flowchart LR
    Upload["PDF upload"] --> Validation["Validate type, size and parsing limits"]
    Validation --> Extraction["Extract PDF text with page numbers"]
    Extraction --> Chunks["Create page-aware text chunks"]
    Chunks --> Embedding["Generate chunk embeddings with Ollama"]
    Embedding --> Database[("Persist document and chunks in PostgreSQL")]
```

Validation rejects malformed, oversized, or unusable files. The ingestion transaction stores metadata, chunk text, page references, and vectors. The original file remains with the user. Text extraction requires a usable text layer.

## Retrieval-augmented answering

```mermaid
flowchart TD
    Question["User question and optional document scope"] --> Embedding["Embed query with Ollama"]
    Embedding --> Search["pgvector cosine similarity search"]
    Search --> Context["Filter, deduplicate and budget evidence"]
    Context --> Enough{"Usable evidence?"}
    Enough -->|yes| LLM["Select or generate answer evidence with Ollama"]
    LLM --> Validate["Validate source IDs, quotations and evidence for the active profile"]
    Validate --> Accepted{"Evidence accepted?"}
    Accepted -->|yes| Answer["Answer with source citations"]
    Accepted -->|no| Abstain["Abstain"]
    Enough -->|no| Abstain
```

Similarity search can be scoped to a document. RAG applies its own evidence limits after retrieval. The configured profile controls passage or quote handling and whether a model verification step is used. A verified quotation gives a reader a source to inspect, with content accuracy measured separately.

## Document intelligence workflows

```mermaid
flowchart LR
    Request["Analysis or comparison request"] --> Retrieve["Read selected documents and passages"]
    Retrieve --> Tools["Run bounded, sequential tools"]
    Tools --> Findings["Extract structured findings or compare documents"]
    Findings --> Evidence["Verify citations and report coverage"]
    Evidence --> Save[("Save workflow record and findings")]
    Save --> History["Reopen from Workflow History"]
    Save --> Export["Render PDF, CSV or JSON on request"]
```

The backend runs workflows synchronously with processing and coverage limits. Comparison can use structured extraction and a fallback for prose. Analysis uses deterministic rules and bounded model-assisted extraction where applicable. Findings can carry verification or human-review flags. Partial results expose coverage limitations. Reports use saved findings and quotations directly, so downloading the same workflow does not run inference again.

[Workflow contracts and limits](../backend/WORKFLOWS.md) · [Security boundary](../backend/SECURITY.md)

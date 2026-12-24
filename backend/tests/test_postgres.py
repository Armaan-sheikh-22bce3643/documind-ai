import os
from asyncio import sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.analysis_models import AnalysisLimits
from app.chunking import TextChunk
from app.database import create_database_engine, database_url
from app.embeddings import EMBEDDING_DIMENSION, get_embedding_service
from app.main import app
from app.migrate import apply_migrations
from app.ollama import OllamaTimeout, get_ollama_service
from app.repository import DocumentRepository, get_repository
from app.workflow_api import get_analysis_limits, get_workflow_store
from app.workflow_models import CompareRequest, Operation, Step, WorkflowError
from app.workflow_store import WorkflowStore


@pytest.fixture
def repository():
    if os.getenv("DOCUMIND_TEST_DATABASE") != "1":
        pytest.skip("Set DOCUMIND_TEST_DATABASE=1 to run against a local pgvector database.")

    schema = f"documind_test_{uuid4().hex}"
    url = database_url()
    admin = create_database_engine(url)
    test_engine = create_database_engine(
        url.update_query_dict({"options": f"-csearch_path={schema},public"})
    )
    try:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        try:
            assert apply_migrations(test_engine) == ["001_documents.sql", "002_workflows.sql", "003_analysis_workflows.sql"]
            assert apply_migrations(test_engine) == []
            yield DocumentRepository(test_engine)
        finally:
            test_engine.dispose()
            with admin.begin() as connection:
                connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
    finally:
        admin.dispose()


@pytest.fixture
def api(monkeypatch, repository):
    service = SimpleNamespace(
        model="embeddinggemma", embed_texts=AsyncMock(return_value=[unit_vector(0)])
    )
    monkeypatch.setitem(app.dependency_overrides, get_repository, lambda: repository)
    monkeypatch.setitem(app.dependency_overrides, get_embedding_service, lambda: service)
    monkeypatch.setitem(app.dependency_overrides, get_workflow_store, lambda: WorkflowStore(repository.engine))
    with TestClient(app, base_url="http://localhost") as client:
        yield client, service


def unit_vector(index):
    vector = [0.0] * EMBEDDING_DIMENSION
    vector[index] = 1.0
    return vector


def workflow_documents(repository, *, prose=False):
    texts = [
        "Apply for annual leave at the Pine desk." if prose else "Annual leave: Staff receive 20 days.",
        "Apply for annual leave at the Ash desk." if prose else "Annual leave: Staff receive 24 days.",
    ]
    ids = [
        repository.save_document(
            filename=f"policy-{side}.pdf", page_count=1, embedding_model="embeddinggemma",
            chunks=[TextChunk(1, content)], vectors=[unit_vector(0)],
        )
        for side, content in enumerate(texts)
    ]
    return CompareRequest(document_a_id=ids[0], document_b_id=ids[1])


def analysis_document(repository):
    return str(repository.save_document(
        filename="contract.pdf", page_count=1, embedding_model="embeddinggemma",
        chunks=[TextChunk(1, "The Supplier must submit the plan by 5 June 2027.")], vectors=[unit_vector(0)],
    ))


def test_analysis_persists_and_coexists_with_comparison(repository, api):
    client, _ = api
    document = analysis_document(repository)
    response = client.post("/api/workflows/analyze", json={"document_id": document, "operations": ["deadlines"]})
    assert response.status_code == 201
    record = response.json()
    assert record["status"] == "completed" and record["workflow_type"] == "analyze"
    assert record["document_id"] == document and record["operations"] == ["deadlines"]
    assert record["result"]["findings"][0]["calendar_date"] == "2027-06-05"
    assert [step["operation"] for step in record["steps"]] == [
        "document_metadata", "read_passages", "extract_analysis_findings", "verify_analysis_findings",
    ]
    pair = workflow_documents(repository)
    comparison = client.post("/api/workflows/compare", json=pair.model_dump(mode="json")).json()
    assert comparison["workflow_type"] == "compare" and "document_id" not in comparison
    assert client.get(f"/api/workflows/{record['workflow_id']}").json() == record
    listed = {workflow["workflow_id"]: workflow for workflow in client.get("/api/workflows").json()}
    assert listed == {item["workflow_id"]: item for item in (comparison, record)}


def test_analysis_rejects_missing_document_and_invalid_operations(repository, api):
    client, _ = api
    endpoint = "/api/workflows/analyze"
    assert client.post(endpoint, json={"document_id": str(uuid4()), "operations": ["deadlines"]}).status_code == 404
    document = analysis_document(repository)
    for operations in ([], ["deadlines", "deadlines"], ["run_shell"]):
        assert client.post(endpoint, json={"document_id": document, "operations": operations}).status_code == 422
    assert client.get("/api/workflows").json() == []


def test_analysis_persists_partial_results_when_ollama_times_out(repository, api, monkeypatch):
    client, _ = api
    service = SimpleNamespace(generate=AsyncMock(side_effect=OllamaTimeout("private timeout detail")))
    monkeypatch.setitem(app.dependency_overrides, get_ollama_service, lambda: service)
    response = client.post("/api/workflows/analyze", json={
        "document_id": analysis_document(repository), "operations": ["obligations"],
    })
    assert response.status_code == 201
    record = response.json()
    assert record["status"] == "partial" and len(record["result"]["findings"]) == 1
    assert service.generate.await_count == 1
    assert "private timeout detail" not in response.text
    assert client.get(f"/api/workflows/{record['workflow_id']}").json() == record
    export = client.get(f"/api/workflows/{record['workflow_id']}/export?format=json")
    assert export.status_code == 200
    assert export.json()["partial"] and export.json()["findings"][0]["operation"] == "obligations"
    assert service.generate.await_count == 1


@pytest.mark.parametrize("limit,code", [("steps", "execution_limit"), ("time", "timeout")])
def test_analysis_persists_execution_limit_failures(repository, api, monkeypatch, limit, code):
    client, _ = api

    async def slow_generator(*args, **kwargs):
        await sleep(10)

    service = SimpleNamespace(generate=AsyncMock(side_effect=slow_generator))
    limits = AnalysisLimits(steps=1) if limit == "steps" else AnalysisLimits(timeout_seconds=1)
    monkeypatch.setitem(app.dependency_overrides, get_ollama_service, lambda: service)
    monkeypatch.setitem(app.dependency_overrides, get_analysis_limits, lambda: limits)
    response = client.post("/api/workflows/analyze", json={
        "document_id": analysis_document(repository), "operations": ["obligations"],
    })
    assert response.status_code == 201
    record = response.json()
    assert record["status"] == "failed" and record["error"]["code"] == code and record["result"] is None
    assert service.generate.await_count == (1 if limit == "time" else 0)
    assert client.get(f"/api/workflows/{record['workflow_id']}").json() == record


def test_analysis_database_error_is_safe(repository, api, monkeypatch):
    client, _ = api
    document = analysis_document(repository)
    store = WorkflowStore(repository.engine)

    def unavailable(*args):
        raise SQLAlchemyError("private database detail")

    monkeypatch.setattr(store, "create", unavailable)
    monkeypatch.setitem(app.dependency_overrides, get_workflow_store, lambda: store)
    response = client.post("/api/workflows/analyze", json={"document_id": document, "operations": ["deadlines"]})
    assert response.status_code == 503
    assert "private database detail" not in response.text
    assert client.get("/api/workflows").json() == []


def test_workflow_api_persists_comparison_and_supports_list_and_detail(repository, api):
    client, _ = api
    pair = workflow_documents(repository)
    response = client.post("/api/workflows/compare", json=pair.model_dump(mode="json"))
    assert response.status_code == 201
    record = response.json()
    assert record["status"] == "completed" and record["error"] is None
    assert record["duration_ms"] >= 0 and record["completed_at"]
    assert [step["operation"] for step in record["steps"]] == [
        "document_metadata", "read_passages", "extract_facts", "extract_facts", "compare_facts", "verify_citations",
    ]
    assert record["result"]["findings"][0]["document_b_passage"] == "Staff receive 24 days."
    assert record["result"]["findings"][0]["verification_status"] == "verified"
    assert client.get(f"/api/workflows/{record['workflow_id']}").json() == record
    export = client.get(f"/api/workflows/{record['workflow_id']}/export?format=csv")
    assert export.status_code == 200 and b"source_quotation" in export.content
    assert client.get("/api/workflows?limit=1").json() == [record]
    assert client.get("/api/workflows?limit=1&offset=1").json() == []
    assert client.get(f"/api/workflows/{uuid4()}").status_code == 404


def test_invalid_comparison_ids_do_not_create_workflows(repository, api):
    client, _ = api
    document = str(workflow_documents(repository).document_a_id)
    assert client.post("/api/workflows/compare", json={
        "document_a_id": document, "document_b_id": str(uuid4()),
    }).status_code == 404
    assert client.post("/api/workflows/compare", json={
        "document_a_id": document, "document_b_id": document,
    }).status_code == 422
    assert client.get("/api/workflows").json() == []


def test_model_timeout_is_persisted_without_private_exception_text(repository, api, monkeypatch):
    client, _ = api
    pair = workflow_documents(repository, prose=True)
    generator = SimpleNamespace(generate=AsyncMock(side_effect=OllamaTimeout("private upstream content")))
    monkeypatch.setitem(app.dependency_overrides, get_ollama_service, lambda: generator)
    response = client.post("/api/workflows/compare", json=pair.model_dump(mode="json"))
    assert response.status_code == 201 and "private upstream" not in response.text
    failed = response.json()
    assert failed["status"] == "failed" and failed["result"] is None
    assert failed["error"]["code"] == "timeout"
    assert failed["steps"][-1]["operation"] == "extract_facts" and failed["steps"][-1]["status"] == "failed"
    assert client.get(f"/api/workflows/{failed['workflow_id']}").json() == failed


def test_workflow_store_constraints_rollback_and_finished_state_is_immutable(repository):
    store = WorkflowStore(repository.engine)
    pair = workflow_documents(repository)
    with pytest.raises(IntegrityError):
        store.create(CompareRequest(document_a_id=pair.document_a_id, document_b_id=uuid4()))
    assert store.list(10, 0) == []
    record = store.create(pair)
    step = Step(operation=Operation.METADATA, status="completed", duration_ms=2)
    assert store.checkpoint(record.workflow_id, step)
    error = WorkflowError(code="first", message="First outcome.")
    finished = store.finish(record.workflow_id, error=error)
    assert finished.status == "failed" and finished.steps == (step,)
    assert not store.checkpoint(record.workflow_id, step)
    assert store.finish(record.workflow_id, error=WorkflowError(code="second", message="Second outcome.")) == finished


def test_stale_running_workflow_expires_without_losing_checkpoints(repository):
    store = WorkflowStore(repository.engine)
    record = store.create(workflow_documents(repository))
    step = Step(operation=Operation.READ, status="completed", duration_ms=1)
    assert store.checkpoint(record.workflow_id, step)
    with repository.engine.begin() as connection:
        connection.execute(text("""
            UPDATE workflow_executions
            SET created_at = clock_timestamp() - INTERVAL '120 seconds',
                expires_at = clock_timestamp() - INTERVAL '1 second'
            WHERE workflow_id = :id
        """), {"id": record.workflow_id})
    expired = store.get(record.workflow_id)
    assert expired.status == "interrupted"
    assert expired.error.code == "interrupted" and expired.steps == (step,)
    assert expired.duration_ms >= 119000
    assert store.finish(record.workflow_id, error=WorkflowError(code="late", message="Late outcome.")) == expired


def test_long_document_workflow_prioritizes_late_passages_and_reports_partial_coverage(repository, api):
    client, embeddings = api
    a = repository.save_document(
        filename="long.pdf", page_count=13, embedding_model="embeddinggemma",
        chunks=[TextChunk(i + 1, f"Section {i}: Staff receive {i + 1} days.") for i in range(13)],
        vectors=[unit_vector(1)] * 12 + [unit_vector(0)],
    )
    b = workflow_documents(repository).document_b_id
    result = client.post("/api/workflows/compare", json={
        "document_a_id": str(a), "document_b_id": str(b),
    }).raise_for_status().json()
    assert result["status"] == "completed"
    coverage = result["result"]["document_a"]
    assert coverage["inspected_chunks"] == 12 and 13 in coverage["inspected_pages"]
    assert not coverage["complete"]
    embeddings.embed_texts.assert_awaited_once()
    assert "retrieve_chunks" in {item["operation"] for item in result["steps"]}
    assert all(finding["finding_type"] == "unmatched" for finding in result["result"]["findings"])


def save(repository, filename, chunks, vectors, model="embeddinggemma"):
    return repository.save_document(
        filename=filename,
        page_count=2,
        embedding_model=model,
        chunks=chunks,
        vectors=vectors,
    )


def test_library_statistics_count_pages_once_per_document(repository, api):
    client, _ = api
    assert client.get("/api/documents/stats").json() == {
        "document_count": 0, "indexed_page_count": 0, "indexed_chunk_count": 0,
    }
    save(repository, "two-chunks.pdf", [TextChunk(1, "first"), TextChunk(1, "second")],
         [unit_vector(0), unit_vector(1)])
    save(repository, "another.pdf", [TextChunk(1, "third")], [unit_vector(0)])
    assert client.get("/api/documents/stats").json() == {
        "document_count": 2, "indexed_page_count": 2, "indexed_chunk_count": 3,
    }


def test_persistence_listing_and_retrieval(repository, api):
    client, _ = api
    first_id = save(repository, "old.pdf", [TextChunk(1, "older")], [unit_vector(1)])
    second_id = save(
        repository, "new.pdf", [TextChunk(1, "first"), TextChunk(2, "second")],
        [unit_vector(0), unit_vector(1)],
    )
    results = client.get("/api/documents").raise_for_status().json()
    assert [entry["document_id"] for entry in results] == [str(second_id), str(first_id)]
    document = client.get(f"/api/documents/{second_id}").raise_for_status().json()
    assert document == results[0]
    assert document["chunk_count"] == 2
    assert document["created_at"] and set(document) == {
        "document_id", "filename", "page_count", "chunk_count", "embedding_model", "created_at",
    }
    with repository.engine.connect() as connection:
        saved = connection.execute(
            text("""
                SELECT chunk_index, page_number, content, vector_dims(embedding)
                FROM document_chunks WHERE document_id = :id ORDER BY chunk_index
            """),
            {"id": second_id},
        ).all()
    assert saved == [(0, 1, "first", 768), (1, 2, "second", 768)]


def test_failed_chunk_insert_rolls_back_document_and_chunks(repository):
    with pytest.raises(IntegrityError):
        save(
            repository, "failed.pdf", [TextChunk(1, "valid"), TextChunk(0, "invalid")],
            [unit_vector(0), unit_vector(1)],
        )
    assert repository.list_documents() == []
    with repository.engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM document_chunks")) == 0


def test_semantic_search_ranks_and_filters_compatible_documents(repository, api):
    client, service = api
    first = save(
        repository, "policy.pdf", [TextChunk(1, "Hours"), TextChunk(2, "Annual leave")],
        [unit_vector(1), unit_vector(0)], model="embeddinggemma:latest",
    )
    second = save(repository, "notes.pdf", [TextChunk(1, "Meetings")], [unit_vector(1)])
    incompatible = save(
        repository, "other.pdf", [TextChunk(1, "Incompatible")], [unit_vector(0)], model="other",
    )
    results = client.post("/api/search", json={"query": "  leave policy  "}).raise_for_status().json()
    assert len(results) == 3
    assert results[0] == {
        "document_id": str(first), "filename": "policy.pdf", "page_number": 2,
        "content": "Annual leave", "similarity_score": 1.0,
    }
    service.embed_texts.assert_awaited_once_with(["leave policy"])

    filtered = client.post(
        "/api/search", json={"query": "leave", "top_k": 1, "document_id": str(second)},
    ).raise_for_status().json()
    assert len(filtered) == 1
    assert filtered[0]["document_id"] == str(second)
    assert filtered[0]["similarity_score"] == 0.0
    limited = client.post("/api/search", json={"query": "leave", "top_k": 1})
    assert limited.status_code == 200 and limited.json() == results[:1]
    mismatch = client.post("/api/search", json={"query": "leave", "document_id": str(incompatible)})
    assert mismatch.status_code == 409

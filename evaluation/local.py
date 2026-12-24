import os
import queue
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from time import monotonic
from uuid import uuid4

import httpx
import pymupdf

from backend.app.database import create_database_engine, database_url
from backend.app.migrate import apply_migrations

ROOT = Path(__file__).resolve().parents[1]
OLLAMA = "http://127.0.0.1:11434"
GENERATION_MODEL = "qwen2.5:1.5b"
EMBEDDING_MODEL = "embeddinggemma"


def model_metadata(client):
    version = client.get(f"{OLLAMA}/api/version", timeout=10).raise_for_status().json()
    installed = client.get(f"{OLLAMA}/api/tags", timeout=10).raise_for_status().json()["models"]
    models = {entry["name"]: entry.get("digest") for entry in installed}
    required = (GENERATION_MODEL, f"{EMBEDDING_MODEL}:latest")
    if not set(required).issubset(models):
        raise ValueError("Install qwen2.5:1.5b and embeddinggemma in the local Ollama service.")
    return {"ollama_version": version["version"], "model_digests": {tag: models[tag] for tag in required}}


def prepare_database():
    current_url = database_url()
    if current_url.host not in {"127.0.0.1", "localhost", "::1"} or current_url.query.get("host"):
        raise ValueError("The benchmark requires a loopback PostgreSQL connection.")
    name = f"documind_eval_{uuid4().hex}"
    admin_engine = create_database_engine(current_url)
    try:
        with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}"')
    finally:
        admin_engine.dispose()
    url = current_url.set(database=name)
    engine = create_database_engine(url)
    try:
        apply_migrations(engine)
    finally:
        engine.dispose()
    return url


@contextmanager
def run_api(url, configuration, *, trace_path=None):
    env = {
        **os.environ,
        "DATABASE_URL": url.render_as_string(hide_password=False),
        "OLLAMA_URL": OLLAMA,
        "OLLAMA_MODEL": GENERATION_MODEL,
        "OLLAMA_EMBEDDING_MODEL": EMBEDDING_MODEL,
        "OLLAMA_TIMEOUT_SECONDS": "180",
        "RAG_MIN_SIMILARITY": str(configuration["min_similarity"]),
        "RAG_MAX_CONTEXT_CHARS": str(configuration["max_context_chars"]),
        "RAG_PROFILE": configuration.get("profile", "baseline"),
        "PDF_CHUNK_SIZE": "800",
        "PDF_CHUNK_OVERLAP": "100",
        "MAX_PDF_UPLOAD_BYTES": "10485760",
    }
    target = "backend.app.main:app"
    if trace_path is not None:
        target = "evaluation.trace_app:create_app"
        env["DOCUMIND_TRACE_PATH"] = str(trace_path.resolve())
        env["DOCUMIND_TRACE_SYNTHETIC_CONTENT"] = "1"
    command = [
        sys.executable, "-m", "uvicorn", target,
        "--host", "127.0.0.1", "--port", "0", "--no-access-log", "--no-use-colors",
    ]
    if trace_path is not None:
        command.append("--factory")
    with subprocess.Popen(
        command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    ) as server:
        lines = queue.Queue()

        def read_logs():
            for line in server.stdout:
                lines.put(line)
            lines.put(None)

        Thread(target=read_logs, daemon=True).start()
        try:
            deadline = monotonic() + 25
            while (remaining := deadline - monotonic()) > 0:
                try:
                    line = lines.get(timeout=remaining)
                except queue.Empty:
                    break
                if line is None:
                    break
                if match := re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", line):
                    yield match[1]
                    return
            raise RuntimeError("The isolated evaluation API did not start.")
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def make_pdf(pages):
    with pymupdf.open() as pdf:
        for text in pages:
            page = pdf.new_page()
            if page.insert_textbox(pymupdf.Rect(55, 65, 535, 780), text, fontsize=12) < 0:
                raise ValueError("A synthetic corpus page does not fit in the PDF.")
        return pdf.tobytes(garbage=4, deflate=True)


def seed_documents(client, base, documents):
    existing = client.get(f"{base}/api/documents").raise_for_status().json()
    if existing != []:
        raise RuntimeError("The isolated evaluation library is not empty.")
    ids = {}
    for name, pages in documents.items():
        response = client.post(
            f"{base}/api/documents/upload",
            files={"file": (name, make_pdf(pages), "application/pdf")},
        ).raise_for_status().json()
        if (
            response["status"] != "processed" or response["embedding_dimension"] != 768
            or response["page_count"] != len(pages) or response["chunk_count"] != len(pages)
        ):
            raise RuntimeError(f"Unexpected ingestion metadata for {name}.")
        ids[name] = response["document_id"]
    return ids

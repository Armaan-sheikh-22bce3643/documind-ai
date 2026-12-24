import os
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, create_engine, make_url
from sqlalchemy.engine import Engine

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


def database_url() -> URL:
    settings = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    if override := settings.get("DATABASE_URL"):
        url = make_url(override)
        if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
            return url.set(drivername="postgresql+psycopg")
        raise ValueError("DATABASE_URL must point to PostgreSQL using Psycopg.")

    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.get("POSTGRES_USER") or "documind",
        password=settings.get("POSTGRES_PASSWORD") or None,
        host=settings.get("POSTGRES_HOST") or "127.0.0.1",
        port=int(settings.get("POSTGRES_PORT") or "55432"),
        database=settings.get("POSTGRES_DB") or "documind",
    )


def create_database_engine(url: URL | None = None) -> Engine:
    url = url if url is not None else database_url()
    options = " ".join((*url.normalized_query.get("options", ()), "-c statement_timeout=5000"))
    return create_engine(
        url,
        connect_args={"connect_timeout": 3, "options": options},
        pool_size=4,
        max_overflow=0,
        pool_pre_ping=True,
        pool_timeout=5,
        hide_parameters=True,
    )

from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .database import create_database_engine

MIGRATION_DIRECTORY = Path(__file__).resolve().parents[1] / "migrations"


def apply_migrations(engine: Engine) -> list[str]:
    applied = []
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(440874615397)"))
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """))
        existing = set(connection.execute(text("SELECT version FROM schema_migrations")).scalars())
        for migration in sorted(MIGRATION_DIRECTORY.glob("*.sql")):
            if migration.name in existing:
                continue
            connection.exec_driver_sql(migration.read_text(encoding="utf-8"))
            connection.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:version)"),
                {"version": migration.name},
            )
            applied.append(migration.name)
    return applied


def main() -> int:
    engine = create_database_engine()
    try:
        applied = apply_migrations(engine)
    except SQLAlchemyError:
        print("Database migration failed. Check the connection and migration permissions.")
        return 1
    finally:
        engine.dispose()

    print(f"Applied {', '.join(applied)}." if applied else "Database migrations are up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

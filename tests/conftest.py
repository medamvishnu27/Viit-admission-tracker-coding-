"""Test setup. Integration tests run only when TEST_DATABASE_URL points at a Postgres database
(an empty scratch database: the tests DROP and recreate the public schema!)."""
import os
import re
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "t" * 48)
TEST_DB = os.environ.get("TEST_DATABASE_URL")
if TEST_DB and "test" not in TEST_DB.rsplit("/", 1)[-1].lower():
    # The integration tests DROP the public schema. Never let them touch a real database.
    raise RuntimeError("TEST_DATABASE_URL must point to a scratch database whose name contains 'test'")
if TEST_DB:
    os.environ["DATABASE_URL"] = TEST_DB


def schema_sql(engine) -> str:
    """schema.sql as-is when pgvector exists; otherwise a stub so tests run on plain Postgres."""
    sql = Path("app/db/schema.sql").read_text()
    from sqlalchemy import text

    try:
        with engine.begin() as c:
            c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        return sql
    except Exception:
        sql = sql.replace("CREATE EXTENSION IF NOT EXISTS vector;", "CREATE DOMAIN vector AS text;")
        sql = sql.replace("vector(768)", "vector")
        sql = re.sub(r"CREATE INDEX IF NOT EXISTS kb_chunks_embedding_idx\s+ON kb_chunks[^;]*;", "", sql)
        return sql

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")


def _endpoint(url: URL) -> tuple[str | None, int | None, str | None, str | None]:
    return url.host, url.port, url.database, url.username


def configure_test_database():
    test_url = os.getenv("SUPABASE_TEST_DB_URL", "").strip()
    if not test_url:
        raise unittest.SkipTest(
            "Set SUPABASE_TEST_DB_URL to a dedicated Supabase test project."
        )

    parsed_test_url = make_url(test_url)
    if parsed_test_url.drivername not in {
        "postgres",
        "postgresql",
        "postgresql+psycopg",
    }:
        raise RuntimeError("SUPABASE_TEST_DB_URL must use PostgreSQL.")

    app_url = os.getenv("SUPABASE_DB_URL")
    if app_url and _endpoint(make_url(app_url)) == _endpoint(parsed_test_url):
        raise RuntimeError(
            "SUPABASE_TEST_DB_URL must point to a separate Supabase project."
        )

    with patch.dict(os.environ, {"SUPABASE_DB_URL": test_url}):
        from basket_app import models
        from basket_app.database import Base, engine

    if _endpoint(engine.url) != _endpoint(parsed_test_url):
        raise RuntimeError("The test engine is not connected to SUPABASE_TEST_DB_URL.")
    return Base, engine


def reset_test_database(engine, base, *, create_schema: bool) -> None:
    base.metadata.drop_all(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    if create_schema:
        base.metadata.create_all(engine)

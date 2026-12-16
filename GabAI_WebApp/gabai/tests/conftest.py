"""Pytest fixtures for GabAI tests (PostgreSQL / psycopg only)."""

from contextlib import contextmanager
import os
from pathlib import Path

from fastapi.testclient import TestClient
import psycopg
from psycopg.rows import dict_row
import pytest

from app.config import Settings, get_settings
from app.db import get_db, init_and_seed_db, normalize_dsn
from app.main import create_app


@pytest.fixture()
def test_env(tmp_path: Path):
    tpl_dir = tmp_path / "templates"
    gen_dir = tmp_path / "generated"
    tpl_dir.mkdir()
    gen_dir.mkdir()

    # Tests run against PostgreSQL only. Point TEST_DATABASE_URL at a throwaway
    # database; otherwise reuse the DATABASE_URL from .env but isolate all test
    # data in dedicated schemas so the application schemas are never touched.
    db_url = os.environ.get("TEST_DATABASE_URL") or Settings().database_url
    test_schema = "gabai_app_test"
    audit_schema = "gabai_test"

    settings = Settings(
        database_url=db_url,
        db_schema=test_schema,
        audit_schema=audit_schema,
        secret_key="test-secret-key-for-pytest-only-32chars-minimum",
        template_storage_dir=str(tpl_dir),
        generated_storage_dir=str(gen_dir),
        seed_admin_username="admin",
        seed_admin_password="TestAdminPassword!2026",
        seed_staff_username="staff1",
        seed_staff_password="TestStaffPassword!2026",
    )

    dsn = normalize_dsn(db_url)
    options = f"-csearch_path={test_schema},{audit_schema},public"

    def _connect() -> psycopg.Connection:
        return psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5, options=options)

    @contextmanager
    def open_conn():
        conn = _connect()
        try:
            yield conn
        finally:
            conn.close()

    # Start from a clean, isolated slate for deterministic runs.
    with psycopg.connect(dsn, connect_timeout=5) as reset_conn:
        reset_conn.execute(f'DROP SCHEMA IF EXISTS "{test_schema}" CASCADE')
        reset_conn.execute(f'DROP SCHEMA IF EXISTS "{audit_schema}" CASCADE')
        reset_conn.commit()

    init_and_seed_db(settings=settings)

    app = create_app()

    def override_get_db():
        conn = _connect()
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        yield client, open_conn, settings

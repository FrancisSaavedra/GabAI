"""Pytest fixtures for GabAI tests."""

import os
from pathlib import Path
import tempfile

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.db import get_db, init_and_seed_db
from app.main import create_app


@pytest.fixture()
def test_env(tmp_path: Path):
    tpl_dir = tmp_path / "templates"
    gen_dir = tmp_path / "generated"
    tpl_dir.mkdir()
    gen_dir.mkdir()

    db_url = os.environ.get("TEST_DATABASE_URL", "sqlite://")
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    pool_kwargs = {"poolclass": StaticPool} if db_url == "sqlite://" else {}

    engine = create_engine(db_url, connect_args=connect_args, **pool_kwargs)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    settings = Settings(
        database_url=db_url,
        secret_key="test-secret-key-for-pytest-only-32chars-minimum",
        template_storage_dir=str(tpl_dir),
        generated_storage_dir=str(gen_dir),
        seed_admin_username="admin",
        seed_admin_password="TestAdminPassword!2026",
        seed_staff_username="staff1",
        seed_staff_password="TestStaffPassword!2026",
    )
    init_and_seed_db(target_engine=engine, settings=settings)

    app = create_app()

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        yield client, TestingSessionLocal, settings

"""API tests run against a separate PostgreSQL database (default: reco_hub_test)."""

import os
import secrets

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg:///reco_hub_test")
os.environ["SECRET_KEY"] = secrets.token_urlsafe(48)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import models  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, _session_factory, get_engine  # noqa: E402
from app.security import hash_password  # noqa: E402

PASSWORD = secrets.token_urlsafe(12)


@pytest.fixture(scope="session", autouse=True)
def data_dir(tmp_path_factory):
    path = tmp_path_factory.mktemp("store")
    os.environ["DATA_DIR"] = str(path)
    get_settings.cache_clear()
    return path


@pytest.fixture(autouse=True)
def fresh_db(data_dir):
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(models.AUDIT_GUARD_SQL))
    db = _session_factory()()
    for username, role in [("maker1", "maker"), ("maker2", "maker"), ("checker1", "checker"), ("admin1", "admin"),
                           ("super1", "superadmin")]:
        db.add(models.User(username=username, display_name=username.title(), role=role,
                           password_hash=hash_password(PASSWORD)))
    db.commit()
    db.close()
    yield


@pytest.fixture
def client():
    from app.main import create_app

    return TestClient(create_app())


@pytest.fixture
def login():
    from app.main import create_app

    def _login(username: str) -> TestClient:
        c = TestClient(create_app())
        r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
        assert r.status_code == 200, r.text
        return c

    return _login

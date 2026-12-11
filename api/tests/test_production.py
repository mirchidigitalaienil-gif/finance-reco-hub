"""What a server deployment relies on: login lockout, headers, production mode, accounts, static files."""

import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app import users
from app.config import get_settings
from app.db import _session_factory
from conftest import PASSWORD


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("COOKIE_SECURE", "true")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


def test_five_wrong_passwords_lock_that_username(client):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "maker1", "password": "wrong"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": "maker1", "password": PASSWORD})
    assert r.status_code == 429 and "Too many wrong passwords" in r.json()["detail"]
    assert client.post("/api/auth/login", json={"username": "checker1", "password": PASSWORD}).status_code == 200


def test_security_headers_and_no_caching_of_api_answers(login):
    r = login("maker1").get("/api/auth/me")
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"


def test_production_hides_api_docs_and_marks_cookie_secure(production):
    c = TestClient(app_main.create_app(), base_url="https://testserver")
    assert c.get("/api/docs").status_code == 404 and c.get("/api/openapi.json").status_code == 404
    r = c.post("/api/auth/login", json={"username": "maker1", "password": PASSWORD})
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


def test_production_refuses_dev_users(production):
    from app import seed

    with pytest.raises(SystemExit, match="no dev users"):
        seed.main()


def _run(*argv, password=None):
    db = _session_factory()()
    try:
        return users.run(db, users.parser().parse_args(list(argv)), password_prompt=lambda: password)
    finally:
        db.close()


def test_accounts_add_reset_disable(client):
    assert "Added adya (maker)" == _run("add", "adya", "--name", "Adya Thakur", "--role", "maker", password="first-pass-123")
    assert client.post("/api/auth/login", json={"username": "adya", "password": "first-pass-123"}).json()["display_name"] == "Adya Thakur"
    _run("passwd", "adya", password="second-pass-456")
    assert client.post("/api/auth/login", json={"username": "adya", "password": "first-pass-123"}).status_code == 401
    _run("disable", "adya")
    assert client.post("/api/auth/login", json={"username": "adya", "password": "second-pass-456"}).status_code == 401
    assert "adya" in _run("list") and "disabled" in _run("list")
    with pytest.raises(SystemExit, match="already exists"):
        _run("add", "adya", "--name", "Again", "--role", "maker", password="x" * 12)


def test_password_prompt_checks_length_and_repeat():
    answers = iter(["short"])
    with pytest.raises(SystemExit, match="at least"):
        users.ask_password(lambda _: next(answers))
    answers = iter(["long-enough-1", "long-enough-2"])
    with pytest.raises(SystemExit, match="differ"):
        users.ask_password(lambda _: next(answers))


def test_built_app_serves_logo_and_screens_but_nothing_outside(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "brand").mkdir()
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "brand" / "logo.png").write_bytes(b"PNG")
    (tmp_path / "secret.txt").write_text("not for the web")
    monkeypatch.setattr(app_main, "WEB_DIST", dist)
    c = TestClient(app_main.create_app())
    assert c.get("/brand/logo.png").content == b"PNG"
    page = c.get("/bank/runs/12")
    assert page.text == "<html>app</html>" and page.headers["Cache-Control"] == "no-cache"
    assert "not for the web" not in c.get("/..%2Fsecret.txt").text
    assert c.get("/api/nothing-here").status_code == 404

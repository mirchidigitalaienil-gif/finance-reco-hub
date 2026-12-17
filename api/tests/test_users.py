"""Users screen: super admins manage accounts (ordinary admins do not); everyone changes their own password."""

from fastapi.testclient import TestClient


def _add(admin, username="Adya.Thakur@TimesGroup.com", role="maker", password="first-pass-123"):
    return admin.post("/api/users", json={"username": username, "display_name": "Adya Thakur", "role": role,
                                          "password": password})


def _sign_in(client: TestClient, username: str, password: str):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def test_only_super_admins_manage_users(login):
    assert login("maker1").get("/api/users").status_code == 403
    assert login("checker1").post("/api/users", json={}).status_code in (403, 422)
    admin = login("admin1")  # an ordinary admin: settings yes, accounts no
    assert admin.get("/api/users").status_code == 403
    assert admin.put("/api/users/1/password", json={"password": "x" * 12}).status_code == 403
    assert admin.get("/api/bank/settings").status_code == 200
    names = [u["username"] for u in login("super1").get("/api/users").json()]
    assert {"admin1", "maker1", "checker1", "super1"} <= set(names)


def test_super_admin_can_do_what_an_admin_can(login):
    assert login("super1").get("/api/bank/settings").status_code == 200
    assert login("super1").get("/api/bank/runs").status_code == 200


def test_new_person_signs_in_any_case_and_must_choose_a_password(login, client):
    admin = login("super1")
    r = _add(admin)
    assert r.status_code == 200 and r.json()["username"] == "adya.thakur@timesgroup.com" and r.json()["must_change_password"]
    me = _sign_in(client, "ADYA.thakur@timesgroup.com", "first-pass-123").json()
    assert me["must_change_password"]
    assert client.get("/api/bank/runs").status_code == 403  # nothing else until the password is changed
    assert client.put("/api/auth/password", json={"current_password": "nope", "new_password": "x" * 12}).status_code == 403
    assert client.put("/api/auth/password", json={"current_password": "first-pass-123", "new_password": "short"}).status_code == 422
    r = client.put("/api/auth/password", json={"current_password": "first-pass-123", "new_password": "my-own-pass-456"})
    assert r.status_code == 200 and not r.json()["must_change_password"]
    assert client.get("/api/bank/runs").status_code == 200
    users = {u["username"]: u for u in admin.get("/api/users").json()}
    assert users["adya.thakur@timesgroup.com"]["last_sign_in"]


def test_admin_changes_role_name_username_password_and_disables(login, client):
    admin = login("super1")
    uid = _add(admin, username="adya").json()["id"]
    r = admin.patch(f"/api/users/{uid}", json={"role": "checker", "display_name": "Adya T.", "username": "adya.t"})
    assert r.status_code == 200 and r.json()["role"] == "checker" and r.json()["username"] == "adya.t"
    assert admin.patch(f"/api/users/{uid}", json={"username": "maker1"}).status_code == 409  # taken
    assert admin.put(f"/api/users/{uid}/password", json={"password": "reset-pass-789"}).status_code == 200
    assert _sign_in(client, "adya.t", "reset-pass-789").json()["must_change_password"]
    assert admin.patch(f"/api/users/{uid}", json={"active": False}).status_code == 200
    assert client.get("/api/auth/me").status_code == 401  # signed out at once
    assert _sign_in(TestClient(client.app), "adya.t", "reset-pass-789").status_code == 401


def test_super_admin_cannot_lock_themselves_out_and_one_always_stays(login):
    admin = login("super1")
    me = next(u for u in admin.get("/api/users").json() if u["username"] == "super1")
    assert admin.patch(f"/api/users/{me['id']}", json={"role": "admin"}).status_code == 409
    assert admin.patch(f"/api/users/{me['id']}", json={"active": False}).status_code == 409
    second = _add(admin, username="chintan", role="superadmin").json()
    assert admin.patch(f"/api/users/{second['id']}", json={"role": "admin"}).status_code == 200  # super1 remains
    plain = next(u for u in admin.get("/api/users").json() if u["username"] == "admin1")
    assert admin.patch(f"/api/users/{plain['id']}", json={"active": False}).status_code == 200  # no guard on admins


def test_last_super_admin_cannot_be_removed_from_the_server_command():
    import pytest

    from app import users
    from app.db import _session_factory

    db = _session_factory()()
    try:
        with pytest.raises(SystemExit, match="last active super admin"):
            users.run(db, users.parser().parse_args(["role", "super1", "admin"]))
    finally:
        db.close()


def test_bad_input_is_explained(login):
    admin = login("super1")
    assert "Username" in _add(admin, username="a b").json()["detail"]
    assert "at least 10" in _add(admin, password="short").json()["detail"]
    assert _add(admin, role="boss").status_code == 422
    assert _add(admin, username="MAKER1").status_code == 409  # same as maker1


def test_every_change_is_audited(login):
    from sqlalchemy import select

    from app.db import _session_factory
    from app.models import AuditLog

    admin = login("super1")
    uid = _add(admin, username="adya").json()["id"]
    admin.patch(f"/api/users/{uid}", json={"role": "checker"})
    admin.put(f"/api/users/{uid}/password", json={"password": "reset-pass-789"})
    db = _session_factory()()
    actions = db.scalars(select(AuditLog.action).where(AuditLog.entity == "user", AuditLog.entity_id == str(uid))).all()
    db.close()
    assert {"user_created", "user_changed", "user_password_set"} <= set(actions)

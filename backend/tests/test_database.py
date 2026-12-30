"""The API against real PostgreSQL with Row Level Security."""
import uuid

import pytest
from fastapi.testclient import TestClient
from postgrest import SyncPostgrestClient

from api import auth
from api.main import app
from conftest import token

client = TestClient(app)


def analysis(*reqs):
    return {"project_overview": "Shop", "requirements": [
        {"id": i, "description": d, "category": "functional", "status": "CONFIRMED", "moscow": "Should"}
        for i, d in reqs]}


@pytest.fixture
def world(rest):
    """Two real users. `act(user)` makes later requests run with that user's token."""
    import psycopg
    db_url, base = rest
    with psycopg.connect(db_url, autocommit=True) as db:
        users = [str(db.execute("insert into auth.users (email, email_confirmed_at) values (%s, now()) returning id",
                                (f"{uuid.uuid4().hex}@example.com",)).fetchone()[0]) for _ in range(2)]

    def rest_client(user):
        return SyncPostgrestClient(base, headers={"Authorization": f"Bearer {token(user)}"})

    def act(user):
        app.dependency_overrides[auth.current_user] = lambda: {"id": user, "email": "x@example.com", "token": "t"}
        app.dependency_overrides[auth.database] = lambda: rest_client(user)

    yield users, act, rest_client, db_url
    app.dependency_overrides.clear()


def create(name="Shop"):
    r = client.post("/api/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def save(pid, *reqs, **extra):
    r = client.post(f"/api/projects/{pid}/versions", json={"analysis": analysis(*reqs), **extra})
    assert r.status_code == 201, r.text
    return r.json()


def test_project_crud(world):
    (a, _), act, *_ = world
    act(a)
    pid = create("  Shop  ")
    assert client.patch(f"/api/projects/{pid}", json={"name": "Bakery", "description": "Bread"}).status_code == 204
    got = client.get(f"/api/projects/{pid}").json()
    assert (got["name"], got["data"]["description"]) == ("Bakery", "Bread")
    assert [p["id"] for p in client.get("/api/projects?search=BAK").json()] == [pid]
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_versions_history_review_and_change_requests(world):
    (a, _), act, *_ = world
    act(a)
    pid = create()
    first = save(pid, ("R1", "Cart"), ("R2", "Pay"), request="Build a shop")
    second = save(pid, ("R1", "Basket"), ("R3", "Login"))
    assert (first["version_number"], second["version_number"]) == (1, 2)
    newest = client.get(f"/api/projects/{pid}/history").json()[0]
    assert (newest["added"], newest["modified"], newest["removed"]) == (["R3"], ["R1"], ["R2"])
    assert client.get(f"/api/projects/{pid}").json()["data"]["request"] == "Build a shop"
    assert client.post(f"/api/projects/{pid}/decisions",
                       json={"kind": "approved", "requirement_id": "R1"}).status_code == 201
    assert client.post(f"/api/projects/{pid}/freeze", json={"version_id": second["id"]}).status_code == 204
    assert client.get(f"/api/projects/{pid}").json()["status"] == "Approved"
    r = client.post(f"/api/projects/{pid}/change-requests",
                    json={"frozen_version_id": second["id"], "description": "Gift cards"})
    assert r.status_code == 201
    assert len(client.get(f"/api/projects/{pid}/change-requests").json()) == 1


def test_status_rules_are_enforced_and_failures_change_nothing(world):
    (a, _), act, *_ = world
    act(a)
    pid = create()
    version = save(pid, ("R1", "Cart"))
    assert client.patch(f"/api/projects/{pid}", json={"status": "Completed"}).status_code == 204
    r = client.patch(f"/api/projects/{pid}", json={"status": "Approved", "name": "Other"})
    assert r.status_code == 409
    assert client.get(f"/api/projects/{pid}").json()["name"] == "Shop"
    # Freeze would move Completed back to Approved: the whole transaction must roll back.
    assert client.post(f"/api/projects/{pid}/freeze", json={"version_id": version["id"]}).status_code == 409


def test_failed_freeze_leaves_version_unfrozen(world):
    (a, _), act, rest_client, _ = world
    act(a)
    pid = create()
    vid = save(pid, ("R1", "Cart"))["id"]
    client.patch(f"/api/projects/{pid}", json={"status": "Completed"})
    client.post(f"/api/projects/{pid}/freeze", json={"version_id": vid})
    assert rest_client(a).table("versions").select("scope_frozen").eq("id", vid).execute().data[0][
        "scope_frozen"] is False


def test_saved_snapshots_and_audit_rows_cannot_be_rewritten(world):
    (a, _), act, rest_client, _ = world
    act(a)
    pid = create()
    save(pid, ("R1", "Cart"))
    db = rest_client(a)
    for attempt in (db.table("versions").update({"analysis_json": {}}).eq("project_id", pid),
                    db.table("versions").delete().eq("project_id", pid),
                    db.table("change_history").delete().eq("project_id", pid)):
        with pytest.raises(Exception, match="permission denied"):
            attempt.execute()
    assert client.delete(f"/api/projects/{pid}").status_code == 204  # cascade still works


def test_users_cannot_reach_each_others_data(world):
    (a, b), act, rest_client, _ = world
    act(a)
    pid = create()
    vid = save(pid, ("R1", "Cart"))["id"]
    client.post(f"/api/projects/{pid}/decisions", json={"kind": "approved", "requirement_id": "R1"})
    client.patch("/api/profile", json={"full_name": "Alice"})

    act(b)
    assert client.get("/api/projects").json() == []
    for path in ("", "/versions", "/history", "/decisions", "/change-requests"):
        assert client.get(f"/api/projects/{pid}{path}").status_code == 404, path
    for method, path, body in [
            ("patch", "", {"name": "Stolen"}), ("delete", "", None),
            ("post", "/versions", {"analysis": analysis(("R9", "x"))}),
            ("post", "/decisions", {"kind": "approved", "requirement_id": "R1"}),
            ("post", "/freeze", {"version_id": vid}),
            ("post", "/change-requests", {"frozen_version_id": vid, "description": "x"})]:
        r = client.request(method, f"/api/projects/{pid}{path}", json=body)
        assert r.status_code == 404, (method, path, r.text)
    assert client.get("/api/profile").json()["full_name"] == ""
    # Going around the API straight to the database gets no further.
    db = rest_client(b)
    for table in ("projects", "versions", "change_history", "decision_records", "profiles"):
        assert db.table(table).select("*").execute().data == [], table
    with pytest.raises(Exception, match="row-level security"):
        db.table("decision_records").insert({"project_id": pid, "kind": "x", "requirement_id": "R1"}).execute()
    with pytest.raises(Exception, match="row-level security"):
        db.table("projects").insert({"name": "Planted", "user_id": a}).execute()


def test_anonymous_role_has_no_access(world):
    *_, rest_client, _ = world
    base = rest_client(str(uuid.uuid4()))
    anonymous = SyncPostgrestClient(str(base.base_url).rstrip("/"))
    for attempt in (anonymous.table("projects").select("*"), anonymous.rpc("save_profile", {})):
        with pytest.raises(Exception, match="permission denied"):
            attempt.execute()


def test_stale_save_is_rejected(world):
    (a, _), act, rest_client, _ = world
    act(a)
    pid = create()
    save(pid, ("R1", "Cart"))
    with pytest.raises(Exception, match="newer version"):
        rest_client(a).rpc("save_version", {
            "p_project_id": pid, "p_expected_latest": 0, "p_analysis": {}, "p_tasks": [], "p_change_summary": "",
            "p_history_summary": "", "p_added": [], "p_modified": [], "p_removed": []}).execute()
    assert len(client.get(f"/api/projects/{pid}/versions").json()) == 1


def test_profile_merges_data(world):
    (a, _), act, *_ = world
    act(a)
    client.patch("/api/profile", json={"full_name": "Alice", "data": {"job_title": "PM"}})
    got = client.patch("/api/profile", json={"data": {"onboarded": True}}).json()
    assert got["full_name"] == "Alice" and got["data"] == {"job_title": "PM", "onboarded": True}

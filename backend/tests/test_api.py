import httpx
import pytest
from fastapi.testclient import TestClient

from api import auth
from api.main import app

client = TestClient(app)
ANALYSIS = {"project_overview": "Shop", "requirements": [
    {"id": "R1", "description": "Cart", "category": "functional", "status": "CONFIRMED"}]}
AUTH = {"Authorization": "Bearer token"}


@pytest.fixture
def signed_in():
    app.dependency_overrides[auth.current_user] = lambda: {"id": "u1", "email": "a@b.co"}
    yield
    app.dependency_overrides.clear()


def test_health_is_public():
    assert client.get("/health").json() == {"status": "ok"}


def test_every_api_route_rejects_anonymous_requests():
    routes = [(m, p) for p, ops in app.openapi()["paths"].items() if p.startswith("/api/") for m in ops]
    assert len(routes) == 29
    for method, path in routes:
        url = path.replace("{project_id}", "1")
        assert client.request(method, url, json={}).status_code == 401, (method, path)


def test_fails_closed_without_supabase(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    assert client.post("/api/srs", json=ANALYSIS, headers=AUTH).status_code == 503


@pytest.mark.parametrize("supabase_status, expected", [(200, 200), (401, 401), (500, 503)])
def test_token_is_checked_with_supabase(monkeypatch, supabase_status, expected):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "test-key")
    monkeypatch.setattr(auth.httpx, "get", lambda *a, **k: httpx.Response(
        supabase_status, json={"id": "u1", "email": "a@b.co"}))
    assert client.post("/api/srs", json=ANALYSIS, headers=AUTH).status_code == expected


def test_ai_routes_without_a_key(signed_in, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    r = client.post("/api/analyse", json={"text": "Build me an online bakery store"}, headers=AUTH)
    assert r.status_code == 503


def test_pure_operations_and_exports(signed_in):
    assert "Cart" in client.post("/api/brief", json={"analysis": ANALYSIS}).json()["markdown"]
    assert client.post("/api/apply-answers", json={"analysis": ANALYSIS}).status_code == 200
    srs = client.post("/api/srs", json=ANALYSIS).json()
    for path, body in [("/api/export/srs-pdf", srs), ("/api/export/brief-pdf", {"markdown": "# Brief"})]:
        r = client.post(path, json=body)
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
    reqs = ANALYSIS["requirements"]
    assert client.post("/api/scope-stability", json={"previous": reqs, "latest": []}).json()["removed"] == ["R1"]


def test_cors_allows_only_configured_origin():
    def preflight(origin):
        return client.options("/api/srs", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    assert preflight("http://localhost:5173").headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "access-control-allow-origin" not in preflight("https://evil.example").headers

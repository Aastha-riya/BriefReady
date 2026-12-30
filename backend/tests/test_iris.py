"""IRIS against real PostgreSQL with Row Level Security. Only Groq is replaced."""
from types import SimpleNamespace

from api.routes import analysis as ai
from test_database import client, create, save, world  # noqa: F401


def fake_groq(monkeypatch, seen, fail=False):
    def create_reply(**kwargs):
        if fail:
            raise RuntimeError("provider down")
        seen.append(kwargs["messages"])
        message = SimpleNamespace(content=f"answer {len(seen)}")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])
    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create_reply)))
    monkeypatch.setattr(ai, "Groq", lambda **_: fake)
    monkeypatch.setenv("GROQ_API_KEY", "test")


def ask(question, project_id=None):
    return client.post("/api/iris/chat", json={"question": question, "project_id": project_id})


def test_history_and_context_are_per_project_and_per_user(world, monkeypatch):  # noqa: F811
    (a, b), act, *_ = world
    seen = []
    fake_groq(monkeypatch, seen)
    act(a)
    pid = create()
    save(pid, ("R1", "Secret cart"), request="Build a shop")
    assert ask("first", pid).status_code == 200
    assert len(ask("second", pid).json()) == 4  # upsert extends one conversation
    assert "You cannot change anything" in seen[-1][0]["content"]
    assert "Secret cart" in seen[-1][0]["content"] and "Build a shop" in seen[-1][0]["content"]
    ask("general one")
    assert len(ask("general two").json()) == 4 and "Secret cart" not in seen[-1][0]["content"]

    act(b)
    calls = len(seen)
    assert ask("leak it", pid).status_code == 404 and len(seen) == calls
    assert client.get(f"/api/iris/history?project_id={pid}").status_code == 404
    assert client.get("/api/iris/history").json() == []

    act(a)
    assert client.delete(f"/api/iris/history?project_id={pid}").status_code == 204
    assert client.get(f"/api/iris/history?project_id={pid}").json() == []
    assert len(client.get("/api/iris/history").json()) == 4


def test_failed_reply_saves_nothing(world, monkeypatch):  # noqa: F811
    (a, _), act, *_ = world
    act(a)
    fake_groq(monkeypatch, [], fail=True)
    assert ask("hello").status_code == 502
    assert client.get("/api/iris/history").json() == []

"""supabase/migrate.py against a SQLite file built with the app's own data layer."""
import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT
from core import db
from core.schemas import Analysis, ChangeRequest, DecisionRecord, Requirement

TABLES = ("profiles", "projects", "versions", "change_history", "decision_records", "change_requests", "iris_chats")


def build_sqlite(path, orphan=False):
    db.init_db(path)
    user = db.create_user("old@example.com", "not-a-real-hash", "Old User", "Acme", path)
    other = db.create_project("Empty", user.id, path)
    project = db.create_project("Shop", user.id, path)
    analysis = Analysis(project_overview="Shop – ₹", requirements=[
        Requirement(id="R1", description="Cart", category="functional", status="CONFIRMED", moscow="Must")])
    versions = [db.save_version(project.id, analysis, [{"title": "t", "done": True}], db_path=path) for _ in range(2)]
    db.record_change_history(project.id, versions[0], None, path)
    db.record_decision(project.id, DecisionRecord(id="x", kind="approved", requirement_id="R1", analyst="analyst",
                                                  timestamp="2026-12-30T10:00:00"), path)
    db.set_scope_freeze(project.id, versions[1].id, path)
    db.save_change_request(ChangeRequest(id="", description="More", category="", frozen_version_id=versions[1].id,
                                         timestamp="2026-12-30T11:00:00"), path)
    with db.get_connection(path) as c:
        c.executescript("""
            create table user_meta (user_id integer primary key, data text not null);
            create table project_meta (project_id integer primary key, data text not null);
            create table iris_chat (user_id integer, project_id integer, data text, primary key (user_id, project_id));
        """)
        c.execute("insert into user_meta values (?, ?)", (user.id, '{"job_title": "PM"}'))
        c.execute("insert into project_meta values (?, ?)", (project.id, json.dumps(
            {"request": "Build a shop", "draft": {"version": versions[1].id, "analysis": "{}", "reviewed": ["R1"]}})))
        for pid in (0, project.id):
            c.execute("insert into iris_chat values (?, ?, ?)", (user.id, pid, '[{"role": "user", "content": "hi"}]'))
        if orphan:
            c.execute("insert into projects (name, status, created_at, updated_at) values ('No owner','Draft',"
                      "'2026-01-01','2026-01-01')")
    return project.id, other.id


def run(url, sqlite_path, *flags):
    env = {**os.environ, "DATABASE_URL": url, "SQLITE_PATH": str(sqlite_path), "SOURCE_TIMEZONE": "Asia/Kolkata"}
    return subprocess.run([sys.executable, str(ROOT / "supabase/migrate.py"), *flags], env=env,
                          capture_output=True, text=True)


def counts(url):
    import psycopg
    with psycopg.connect(url) as pg:
        return [pg.execute(f"select count(*) from {t}").fetchone()[0] for t in TABLES]


def add_account(url):
    import psycopg
    with psycopg.connect(url) as pg:
        pg.execute("insert into auth.users (email, email_confirmed_at) values ('OLD@example.com', now())")


@pytest.fixture
def url(new_database):
    return new_database()


def test_dry_run_apply_and_rerun(url, tmp_path):
    import psycopg
    path = tmp_path / "old.db"
    pid, other = build_sqlite(str(path))
    add_account(url)
    before = path.read_bytes()

    dry = run(url, path)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert counts(url) == [0] * len(TABLES)

    applied = run(url, path, "--apply")
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert counts(url) == [1, 2, 2, 1, 1, 1, 2]
    assert list(tmp_path.glob("old.db.backup-*"))
    with psycopg.connect(url) as pg:
        assert [r[0] for r in pg.execute("select id from projects order by id")] == sorted([pid, other])
        data = pg.execute("select data from projects where id=%s", (pid,)).fetchone()[0]
        assert data["draft"]["version"] == 2 and data["request"] == "Build a shop"
        # A time saved without a zone is read in SOURCE_TIMEZONE.
        assert pg.execute("select \"timestamp\" at time zone 'UTC' from decision_records").fetchone()[0].hour == 4
        # New rows continue after the preserved ids.
        new = pg.execute("insert into projects (name, user_id) select 'New', user_id from projects limit 1 "
                         "returning id").fetchone()[0]
        assert new > max(pid, other)
        pg.rollback()

    again = run(url, path, "--apply")
    assert again.returncode == 0, again.stdout + again.stderr
    assert counts(url) == [1, 2, 2, 1, 1, 1, 2]
    assert path.read_bytes() == before


def test_nothing_is_saved_without_a_matching_account(url, tmp_path):
    path = tmp_path / "old.db"
    build_sqlite(str(path))
    result = run(url, path, "--apply")
    assert result.returncode == 1 and "Nothing was saved" in result.stdout
    assert counts(url) == [0] * len(TABLES)


def test_ownerless_records_are_reported_not_dropped_silently(url, tmp_path):
    path = tmp_path / "old.db"
    build_sqlite(str(path), orphan=True)
    add_account(url)
    result = run(url, path, "--apply")
    assert result.returncode == 1 and "projects: 1 record(s) not migrated" in result.stdout
    assert counts(url) == [0] * len(TABLES)
    result = run(url, path, "--apply", "--allow-unmigrated")
    assert "Committed" in result.stdout and counts(url)[1] == 2

"""core.supa against an in-memory stand-in. Real database tests: backend/tests/test_database.py."""
from types import SimpleNamespace

import pytest

from core import supa
from core.db import PersistenceError
from core.schemas import Analysis, Requirement


class Query:
    def __init__(self, store, name):
        self.rows, self.filters, self.op, self.values = store.setdefault(name, []), [], "select", None

    def select(self, _): return self
    def order(self, key, desc=False): self.key, self.desc = key, desc; return self
    def eq(self, k, v): self.filters.append((k, v)); return self
    def insert(self, v): self.op, self.values = "insert", v; return self
    def update(self, v): self.op, self.values = "update", v; return self
    def delete(self): self.op = "delete"; return self

    def execute(self):
        hit = [r for r in self.rows if all(r[k] == v for k, v in self.filters)]
        if self.op == "insert":
            row = {"id": len(self.rows) + 1, "status": "Draft", "created_at": "t", "updated_at": "t", **self.values}
            self.rows.append(row)
            hit = [row]
        elif self.op == "update":
            for r in hit:
                r.update(self.values)
        elif self.op == "delete":
            for r in hit:
                self.rows.remove(r)
        elif hasattr(self, "key"):
            hit = sorted(hit, key=lambda r: r[self.key], reverse=self.desc)
        return SimpleNamespace(data=hit)


def client():
    store = {}

    def rpc(name, p):
        assert name == "save_version"
        row = {"project_id": p["p_project_id"], "version_number": p["p_expected_latest"] + 1,
               "analysis_json": p["p_analysis"], "tasks_json": p["p_tasks"], "change_summary": p["p_change_summary"]}
        return Query(store, "versions").insert(row)

    return SimpleNamespace(table=lambda name: Query(store, name), rpc=rpc)


def test_project_and_versions():
    c = client()
    p = supa.create_project(c, "Demo")
    a = Analysis(project_overview="x", requirements=[Requirement(id="R1", description="d", category="c", status="UNCLEAR")])
    assert supa.save_version(c, p.id, a, []).version_number == 1
    assert supa.save_version(c, p.id, a, []).version_number == 2
    saved = Analysis.model_validate_json(supa.list_versions(c, p.id)[-1].analysis_json)
    assert saved.requirements[0].status == "UNCLEAR"
    supa.rename_project(c, p.id, "New")
    assert [x.name for x in supa.list_projects(c, search="new")] == ["New"]


def test_missing_project_raises():
    with pytest.raises(PersistenceError):
        supa.rename_project(client(), 99, "x")

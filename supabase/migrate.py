"""Copy BriefReady data from SQLite to Supabase. The SQLite file is only read.

Usage:  python supabase/migrate.py            (dry run: does everything, then rolls back)
        python supabase/migrate.py --apply    (backs up the SQLite file, then commits)

DATABASE_URL     Supabase Postgres connection string (required)
SQLITE_PATH      default briefready.db
SOURCE_TIMEZONE  zone of timestamps that were saved without one, e.g. Europe/London. Default UTC.

Run both files in supabase/migrations/ first. Each user must have signed up in Supabase with the
same, confirmed email. All or nothing: if any record cannot be copied or read back identically,
nothing is saved. --allow-unmigrated commits the rest and leaves those records in SQLite.
Projects already copied are skipped, so changes made in SQLite afterwards are NOT copied.
"""
import json
import os
import sqlite3
import sys
from datetime import datetime

import psycopg

CHILDREN = ("versions", "change_history", "decision_records", "change_requests")
JSON_COLUMNS = {"data", "messages", "analysis_json", "tasks_json", "added_ids", "modified_ids", "removed_ids"}


class Migration:
    def __init__(self, old, cur):
        self.old, self.cur = old, cur
        self.tables = {r[0] for r in old.execute("select name from sqlite_master where type='table'")}
        self.counts = {}      # table -> [copied, already present, not migrated]
        self.problems, self.notes = [], []

    def rows(self, table, where="1=1", args=()):
        if table not in self.tables:
            return []
        return [dict(r) for r in self.old.execute(f"select * from {table} where {where}", args)]

    def count(self, table, column, n=1):
        self.counts.setdefault(table, [0, 0, 0])[column] += n

    def insert(self, table, values, returning="id"):
        cols = ",".join(f'"{c}"' for c in values)
        marks = ",".join(["%s"] * len(values))
        override = "overriding system value " if "id" in values and table != "profiles" else ""
        self.cur.execute(f"insert into {table} ({cols}) {override}values ({marks}) returning {returning}",
                         list(values.values()))
        return self.cur.fetchone()[0]

    def verify(self, table, key, values):
        """Read the row back and compare every value we wrote."""
        where = " and ".join(f'"{c}" is not distinct from %s' for c in [*key, *values])
        self.cur.execute(f"select count(*) from {table} where {where}", [*key.values(), *values.values()])
        if self.cur.fetchone()[0] != 1:
            raise RuntimeError(f"Verification failed for {table} {key}. Nothing was saved.")

    def reserve_ids(self):
        """Move identity counters past every old id, so generated ids never take one we want to keep."""
        for table in ("projects", *CHILDREN):
            highest = max((r["id"] for r in self.rows(table)), default=0)
            self.cur.execute(f"select coalesce(max(id), 0) from {table}")
            highest = max(highest, self.cur.fetchone()[0])
            self.cur.execute("select last_value from pg_sequences where schemaname='public' "
                             "and sequencename = %s", (f"{table}_id_seq",))
            row = self.cur.fetchone()
            highest = max(highest, (row and row[0]) or 0)
            # ALTER ... RESTART is rolled back with the transaction (setval would not be).
            self.cur.execute(f"alter table {table} alter column id restart with {highest + 1}")

    def keep_id(self, table, values, old_id):
        """Insert with the old id when it is free; otherwise take a new one and say so."""
        self.cur.execute(f"select 1 from {table} where id = %s", (old_id,))
        if not self.cur.fetchone():
            values = {"id": old_id, **values}
        new_id = self.insert(table, values)
        if new_id != old_id:
            self.notes.append(f"{table}: old id {old_id} was taken, stored as {new_id}")
        self.verify(table, {"id": new_id}, {k: v for k, v in values.items() if k != "id"})
        return new_id

    def run(self):
        self.reserve_ids()
        users = self.rows("users")
        matched = set()
        for user in users:
            self.cur.execute("select id from auth.users where lower(email)=lower(%s) "
                             "and email_confirmed_at is not null", (user["email"],))
            found = self.cur.fetchall()
            if len(found) != 1:
                self.problems.append(f"Old user {user['id']}: no single confirmed Supabase account for that email.")
                continue
            matched.add(user["id"])
            self.user(user, found[0][0])
        # Anything not reached above is counted, never silently dropped.
        for table in ("users", "projects", *CHILDREN, "iris_chat"):
            total = len(self.rows(table))
            missing = total - sum(self.counts.get(table, [0, 0, 0])[:2])
            if missing:
                self.count(table, 2, missing)
                self.problems.append(f"{table}: {missing} record(s) not migrated "
                                     "(no matching account, or the owner or project no longer exists).")

    def user(self, user, uid):
        meta = self.rows("user_meta", "user_id=?", (user["id"],))
        data = meta[0]["data"] if meta else "{}"
        self.cur.execute("select legacy_id from profiles where id=%s", (uid,))
        existing = self.cur.fetchone()
        if existing and existing[0] == user["id"]:
            self.count("users", 1)
        else:
            self.cur.execute(
                "insert into profiles (id, legacy_id, full_name, org_name, data) values (%s,%s,%s,%s,%s) "
                "on conflict (id) do update set legacy_id = excluded.legacy_id, "
                "full_name = coalesce(nullif(profiles.full_name,''), excluded.full_name), "
                "org_name = coalesce(profiles.org_name, excluded.org_name), data = excluded.data || profiles.data",
                (uid, user["id"], user["full_name"], user["org_name"], data))
            self.cur.execute("select 1 from profiles where id=%s and legacy_id=%s and data @> %s::jsonb",
                             (uid, user["id"], data))
            if not self.cur.fetchone():
                raise RuntimeError("Profile verification failed. Nothing was saved.")
            self.count("users", 0)

        chats = {c["project_id"] or 0: c for c in self.rows("iris_chat", "user_id=?", (user["id"],))}
        for project in self.rows("projects", "user_id=?", (user["id"],)):
            self.project(uid, project, chats.pop(project["id"], None))
        if 0 in chats:
            self.chat(uid, None, chats[0])

    def chat(self, uid, project_id, chat):
        self.cur.execute("select messages = %s::jsonb from iris_chats where user_id=%s "
                         "and project_id is not distinct from %s", (chat["data"], uid, project_id))
        found = self.cur.fetchone()
        if found:
            if not found[0]:
                self.problems.append("A different chat already exists for one conversation; it was kept.")
                return
            self.count("iris_chat", 1)
            return
        self.cur.execute("insert into iris_chats (user_id, project_id, messages) values (%s,%s,%s)",
                         (uid, project_id, chat["data"]))
        self.count("iris_chat", 0)

    def project(self, uid, project, chat):
        pid = project["id"]
        children = {t: self.rows(t, "project_id=? order by id", (pid,)) for t in CHILDREN}
        self.cur.execute("select id from projects where user_id=%s and legacy_id=%s", (uid, pid))
        found = self.cur.fetchone()
        if found:
            new_pid = found[0]
            self.count("projects", 1)
            for table, rows in children.items():
                self.cur.execute(f"select count(*) from {table} where project_id=%s", (new_pid,))
                present = min(len(rows), self.cur.fetchone()[0])
                self.count(table, 1, present)
            if chat:
                self.chat(uid, new_pid, chat)
            return

        meta_rows = self.rows("project_meta", "project_id=?", (pid,))
        meta = json.loads(meta_rows[0]["data"]) if meta_rows else {}
        new_pid = self.keep_id("projects", {
            "user_id": uid, "legacy_id": pid, "name": project["name"], "status": project["status"],
            "data": json.dumps(meta), "created_at": project["created_at"], "updated_at": project["updated_at"]}, pid)
        self.count("projects", 0)

        version_ids = {}
        for table, rows in children.items():
            for row in rows:
                old_id = row.pop("id")
                row["project_id"] = new_pid
                if "scope_frozen" in row:
                    row["scope_frozen"] = bool(row["scope_frozen"])
                key = next((k for k in ("version_id", "frozen_version_id") if k in row), None)
                if key:
                    if row[key] not in version_ids:
                        self.problems.append(f"{table} {old_id}: points to a version that does not exist.")
                        continue
                    row[key] = version_ids[row[key]]
                new_id = self.keep_id(table, row, old_id)
                if table == "versions":
                    version_ids[old_id] = new_id
                self.count(table, 0)

        draft = meta.get("draft")
        if draft and draft.get("version") in version_ids:  # autosaved review follows its version
            draft["version"] = version_ids[draft["version"]]
            self.cur.execute("update projects set data=%s where id=%s", (json.dumps(meta), new_pid))
        if chat:
            self.chat(uid, new_pid, chat)


def backup(path):
    target = f"{path}.backup-{datetime.now():%Y%m%d-%H%M%S-%f}"
    source, copy = sqlite3.connect(f"file:{path}?mode=ro", uri=True), sqlite3.connect(target)
    with copy:
        source.backup(copy)
    source.close()
    copy.close()
    return target


def main():
    apply = "--apply" in sys.argv
    path = os.getenv("SQLITE_PATH", "briefready.db")
    if not os.path.exists(path):
        sys.exit(f"No SQLite file at {path}")
    if apply:
        print("Backup written to", backup(path))
    old = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    with psycopg.connect(os.environ["DATABASE_URL"]) as pg, pg.cursor() as cur:
        cur.execute("select set_config('timezone', %s, true)", (os.getenv("SOURCE_TIMEZONE") or "UTC",))
        migration = Migration(old, cur)
        migration.run()
        print(f"{'table':<18}{'copied':>8}{'present':>9}{'not migrated':>14}")
        for table, (copied, present, missing) in migration.counts.items():
            print(f"{table:<18}{copied:>8}{present:>9}{missing:>14}")
        for line in migration.notes + migration.problems:
            print("-", line)
        if not apply:
            pg.rollback()
            print("Dry run: nothing was saved. Add --apply to copy.")
        elif migration.problems and "--allow-unmigrated" not in sys.argv:
            pg.rollback()
            print("Nothing was saved. Fix the problems above, or add --allow-unmigrated.")
        else:
            print("Committed. Passwords are not copied: users keep their new Supabase sign-in.")
    old.close()
    if migration.problems:
        sys.exit(1)


if __name__ == "__main__":
    main()

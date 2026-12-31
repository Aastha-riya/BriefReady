import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getPref } from "../prefs";
import { api } from "../services/apiClient";

type Project = { id: number; name: string; status: string };

export function Projects() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [name, setName] = useState("");
  const query = useSearchParams()[0].get("q") ?? "";
  const [search, setSearch] = useState(query);
  useEffect(() => setSearch(query), [query]);
  const [filter, setFilter] = useState(getPref("filter", "All"));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    () => api<Project[]>("/api/projects").then(setProjects, (e: Error) => setError(e.message)),
    [],
  );
  useEffect(() => void load(), [load]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }

  function create(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await api("/api/projects", { name });
      setName("");
    });
  }

  function rename(p: Project) {
    const next = window.prompt("New project name", p.name)?.trim();
    if (next && next !== p.name) void run(() => api(`/api/projects/${p.id}`, { name: next }, "PATCH"));
  }

  function remove(p: Project) {
    if (window.confirm(`Delete "${p.name}" and all its versions?`))
      void run(() => api(`/api/projects/${p.id}`, undefined, "DELETE"));
  }

  const shown = projects?.filter((p) => (filter === "All" || p.status === filter) && p.name.toLowerCase().includes(search.toLowerCase()));
  return (
    <>
      <h1>Projects</h1>
      <form className="row" onSubmit={create}>
        <input aria-label="New project name" placeholder="New project name" value={name} maxLength={100}
          required onChange={(e) => setName(e.target.value)} />
        <button disabled={busy}>Create project</button>
      </form>
      <input aria-label="Search projects" placeholder="Search projects" value={search}
        onChange={(e) => setSearch(e.target.value)} />
{" "}
      <select aria-label="Status filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
        {["All", "Draft", "Under Review", "Approved", "Completed"].map((s) => <option key={s}>{s}</option>)}
      </select>
      <p role="alert">{error}</p>
      {!shown ? <p role="status">{error ? "" : "Loading…"}</p> : shown.length === 0 ? <p>No projects found.</p> : (
        <ul className="list">
          {shown.map((p) => (
            <li key={p.id} className="row">
              <Link to={`/requirements?project=${p.id}`}>{p.name}</Link>
              <span>{p.status}</span>
              <button disabled={busy} onClick={() => rename(p)}>Rename</button>
              <button disabled={busy} onClick={() => remove(p)}>Delete</button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

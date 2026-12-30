import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../services/apiClient";

type Project = { id: number; name: string; status: string };
type Requirement = { id: string; description: string; status: string; category: string };
type Version = { version_number: number; analysis_json: string };
type Stability = { percent: number; added: string[]; removed: string[]; modified: string[] };
type Data = { versions: number; latest: Requirement[]; numbers?: [number, number]; stability?: Stability; previous: Requirement[] };

const requirements = (v: Version) => (JSON.parse(v.analysis_json) as { requirements: Requirement[] }).requirements;

export function Dashboard() {
  const [params, setParams] = useSearchParams();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Project[]>("/api/projects").then(setProjects, (e: Error) => setError(e.message));
  }, []);
  const selected = params.get("project") ?? (projects?.[0] ? String(projects[0].id) : "");
  useEffect(() => {
    if (selected && !params.get("project")) setParams({ project: selected }, { replace: true });
  }, [selected, params, setParams]);

  return (
    <>
      <h1>Dashboard</h1>
      <p role="alert">{error}</p>
      {!projects ? <p role="status">{error ? "" : "Loading…"}</p> : projects.length === 0 ? (
        <p>No projects yet. <Link to="/">Analyse a request</Link> to create one.</p>
      ) : (
        <>
          <label>Project{" "}
            <select value={selected} onChange={(e) => setParams({ project: e.target.value })}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.status})</option>)}
            </select>
          </label>
          {/* key: a slow response for one project can never appear under another */}
          <Summary key={selected} project={selected} />
        </>
      )}
    </>
  );
}

function Summary({ project }: { project: string }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    async function load() {
      const all = await api<Version[]>(`/api/projects/${project}/versions`);
      // Newest two by version number, whatever order they arrive in.
      const [latest, previous] = [...all].sort((a, b) => b.version_number - a.version_number);
      const next: Data = { versions: all.length, latest: latest ? requirements(latest) : [], previous: [] };
      if (previous) {
        next.previous = requirements(previous);
        next.numbers = [previous.version_number, latest.version_number];
        next.stability = await api<Stability>("/api/scope-stability", { previous: next.previous, latest: next.latest });
      }
      setData(next);
    }
    load().catch((e: Error) => setError(e.message));
  }, [project]);

  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">Loading…</p>;
  if (!data.versions) return <p>This project has no saved version yet.</p>;

  const count = (status: string) => data.latest.filter((r) => r.status === status).length;
  const describe = (id: string) =>
    (data.latest.find((r) => r.id === id) ?? data.previous.find((r) => r.id === id))?.description;
  const { stability, numbers } = data;

  return (
    <>
      <p>
        {data.versions} saved version(s). {count("CONFIRMED")} confirmed, {count("UNCLEAR")} unclear,{" "}
        {count("MISSING")} missing. <Link to={`/requirements?project=${project}`}>Open requirements</Link>
      </p>
      <h2>Scope Stability</h2>
      {!stability || !numbers ? <p>Save a second version to compare.</p> : (
        <>
          <p className="big">{stability.percent.toFixed(1)}%</p>
          <p>Version {numbers[0]} compared with version {numbers[1]}.</p>
          {(["added", "removed", "modified"] as const).map((kind) => stability[kind].length > 0 && (
            <section key={kind}>
              <h3>{kind[0].toUpperCase() + kind.slice(1)}</h3>
              <ul>{stability[kind].map((id) => <li key={id}>{id}: {describe(id)}</li>)}</ul>
            </section>
          ))}
        </>
      )}
    </>
  );
}

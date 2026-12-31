import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../services/apiClient";

export type Req = { id: string; description: string; status: string; category: string; quote?: string | null };
export type Analysis = {
  project_overview: string; requirements: Req[];
  ambiguities: { phrase: string; explanation: string; question: string; priority: string }[];
  scope_risks: { title: string; explanation: string; impact: string; question: string }[];
  contradictions: { statement_a: string; statement_b: string; explanation: string }[];
  dependencies: { source: string; target: string }[];
  clarification_questions: { id: string; question: string; reason: string }[];
  deliverables: { title: string; description: string }[];
  rtm: { statement: string; requirement_ids: string[] }[];
};
export type Version = { id: number; version_number: number; analysis_json: string; tasks_json: string; change_summary: string; created_at: string };
export type Ctx = {
  id: string; analysis: Analysis; version: Version; versions: Version[]; busy: boolean;
  run: (action: () => Promise<unknown>, done?: string) => Promise<void>;
  save: (analysis: Analysis, summary: string) => Promise<void>;
};

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function run(action: () => Promise<unknown>, done = "") {
    setBusy(true);
    setMessage("");
    try {
      await action();
      setMessage(done);
    } catch (e) {
      setMessage((e as Error).message);
    }
    setBusy(false);
  }
  return { busy, message, run };
}

/** Title, project picker and the chosen project's latest version. */
export function ProjectPage({ title, children }: { title: string; children: (ctx: Ctx) => ReactNode }) {
  const [params, setParams] = useSearchParams();
  const [projects, setProjects] = useState<{ id: number; name: string }[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<{ id: number; name: string }[]>("/api/projects").then(setProjects, (e: Error) => setError(e.message));
  }, []);
  const id = params.get("project") ?? (projects?.[0] ? String(projects[0].id) : "");
  useEffect(() => {
    if (id && !params.get("project")) setParams({ project: id }, { replace: true });
  }, [id, params, setParams]);
  return (
    <>
      <h1>{title}</h1>
      <p role="alert">{error}</p>
      {projects?.length === 0 && <p>No projects yet. <Link to="/">Analyse a request</Link> first.</p>}
      {id && projects && (
        <>
          <label>Project{" "}
            <select value={id} onChange={(e) => setParams({ project: e.target.value })}>
              {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>
          <Loaded key={id} id={id}>{children}</Loaded>
        </>
      )}
    </>
  );
}

function Loaded({ id, children }: { id: string; children: (ctx: Ctx) => ReactNode }) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const { busy, message, run } = useAction();
  const load = () => api<Version[]>(`/api/projects/${id}/versions`).then(setVersions);
  useEffect(() => void run(load), [id]);
  const version = versions?.at(-1);
  async function save(analysis: Analysis, summary: string) {
    await api(`/api/projects/${id}/versions`, {
      analysis, tasks: JSON.parse(version!.tasks_json), change_summary: summary, base_version: version!.version_number,
    });
    await load();
  }
  return (
    <>
      <p role="alert">{message}</p>
      {versions && !version && <p>This project has no saved version yet.</p>}
      {versions && version && children({ id, versions, version, busy, run, save, analysis: JSON.parse(version.analysis_json) })}
    </>
  );
}

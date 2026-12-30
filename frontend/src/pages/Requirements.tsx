import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../services/apiClient";

const PRIORITIES = ["Must", "Should", "Could", "Won't"];

type Requirement = {
  id: string; description: string; status: string; category: string;
  moscow?: string | null; moscow_justification?: string | null; moscow_changed_at?: string | null;
};
type Analysis = { requirements: Requirement[] };
type Version = { version_number: number; analysis_json: string; tasks_json: string };

export function Requirements() {
  const project = useSearchParams()[0].get("project");
  // key: switching project starts from clean state.
  return project ? <Editor key={project} project={project} /> : (
    <p>Choose a project on the <Link to="/projects">Projects page</Link>.</p>
  );
}

function Editor({ project }: { project: string }) {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [version, setVersion] = useState<Version | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "saving">("loading");
  const [dirty, setDirty] = useState(false);
  const [message, setMessage] = useState("");

  function show(v: Version | undefined) {
    setVersion(v ?? null);
    setAnalysis(v ? (JSON.parse(v.analysis_json) as Analysis) : null);
    setDirty(false);
  }

  useEffect(() => {
    api<Version[]>(`/api/projects/${project}/versions`)
      .then((all) => show(all.at(-1)), (e: Error) => setMessage(e.message))
      .finally(() => setState("ready"));
  }, [project]);

  // Only a user's choice changes data: nothing is synced from an effect, so it cannot loop.
  function setPriority(id: string, moscow: string) {
    setAnalysis((a) => a && {
      ...a,
      requirements: a.requirements.map((r) => r.id !== id ? r : {
        ...r, moscow, moscow_justification: `Manual: ${moscow}`, moscow_changed_at: new Date().toISOString(),
      }),
    });
    setDirty(true);
    setMessage("");
  }

  async function save() {
    if (!analysis || !version) return;
    setState("saving");
    try {
      show(await api<Version>(`/api/projects/${project}/versions`, {
        analysis, tasks: JSON.parse(version.tasks_json), change_summary: "MoSCoW priorities updated",
        base_version: version.version_number,
      }));
      setMessage("Saved.");
    } catch (e) {
      setMessage((e as Error).message);
    }
    setState("ready");
  }

  return (
    <>
      <h1>Requirements</h1>
      {state === "loading" && <p role="status">Loading…</p>}
      {state !== "loading" && !analysis && !message && <p>This project has no saved version yet.</p>}
      {analysis && (
        <>
          <p>Version {version?.version_number}{dirty ? ", with unsaved changes" : ""}</p>
          <ul className="list">
            {analysis.requirements.map((r) => (
              <li key={r.id}>
                <p><strong>{r.id}</strong> {r.description} <small>({r.status}, {r.category})</small></p>
                <label>MoSCoW priority{" "}
                  <select value={r.moscow ?? ""} disabled={state === "saving"}
                    onChange={(e) => setPriority(r.id, e.target.value)}>
                    <option value="" disabled>Not set</option>
                    {PRIORITIES.map((p) => <option key={p}>{p}</option>)}
                  </select>
                </label>
              </li>
            ))}
          </ul>
          <button onClick={save} disabled={!dirty || state === "saving"}>Save as new version</button>
        </>
      )}
      <p role="alert">{message}</p>
    </>
  );
}

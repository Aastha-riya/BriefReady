import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { api } from "../services/apiClient";
import type { Analysis } from "./common";

type Draft = { text: string; target: string; busy: string; error: string; saved: string; analysis: Analysis | null };
const empty: Draft = { text: "", target: "", busy: "", error: "", saved: "", analysis: null };
// A running request writes here, so leaving the page does not lose it.
const drafts = new Map<string, Draft>();
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => { listeners.add(l); return () => void listeners.delete(l); };

export function Workspace() {
  const userId = useAuth().session!.user.id;
  const draft = useSyncExternalStore(subscribe, () => drafts.get(userId) ?? empty);
  const [projects, setProjects] = useState<{ id: number; name: string }[]>([]);
  const navigate = useNavigate();
  const alive = useRef(true);
  const update = (change: Partial<Draft>) => {
    drafts.set(userId, { ...(drafts.get(userId) ?? empty), ...change });
    listeners.forEach((l) => l());
  };
  useEffect(() => {
    alive.current = true;
    api<{ id: number; name: string }[]>("/api/projects").then(setProjects, (e: Error) => update({ error: e.message }));
    return () => void (alive.current = false);
  }, []);

  async function submit() {
    update({ error: "", saved: "" });
    try {
      let { analysis, target } = drafts.get(userId)!;
      const text = drafts.get(userId)!.text;
      if (!analysis) {
        update({ busy: "Analysing the request…" });
        analysis = await api<Analysis>("/api/analyse", { text });
        update({ analysis });
      }
      update({ busy: "Saving…" });
      if (!target) {
        const name = analysis.project_overview.slice(0, 60) || text.slice(0, 60);
        target = String((await api<{ id: number }>("/api/projects", { name })).id);
        update({ target });
      }
      await api(`/api/projects/${target}/versions`, { analysis, request: text,
        tasks: analysis.deliverables.map((t) => ({ done: false, ...t })) });
      update({ ...empty, saved: target });
      if (alive.current) navigate(`/project?project=${target}`);
    } catch (e) {
      update({ busy: "", error: (e as Error).message });
    }
  }

  return (
    <>
      <h1>New analysis</h1>
      <p className="muted">Paste the client's message. The result is saved automatically.</p>
      <section className="card">
        <textarea aria-label="Client request" rows={10} maxLength={8000} value={draft.text} disabled={!!draft.busy}
          onChange={(e) => update({ text: e.target.value, analysis: null })} placeholder="Paste the client's message" />
        <div className="row">
          <select aria-label="Save to" value={draft.target} disabled={!!draft.busy} onChange={(e) => update({ target: e.target.value })}>
            <option value="">New project</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button onClick={() => void submit()} disabled={!!draft.busy || !draft.text.trim()}>
            {draft.analysis ? "Retry save" : "Analyse request"}
          </button>
        </div>
        {draft.busy && <p role="status" className="loading">{draft.busy}</p>}
        <p role="alert">{draft.error}</p>
        {draft.saved && <p>Saved. <Link to={`/project?project=${draft.saved}`}>Open project</Link></p>}
      </section>
    </>
  );
}

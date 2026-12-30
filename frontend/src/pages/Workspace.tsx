import { useEffect, useState, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { api } from "../services/apiClient";

type Analysis = {
  project_overview: string;
  requirements: { id: string; description: string; status: string; category: string }[];
  clarification_questions: { id: string; question: string }[];
  deliverables: object[];
};
type Draft = { text: string; analysis: Analysis | null; analysed: string; target: string; name: string; saved: string; busy: string; error: string };

const empty: Draft = { text: "", analysis: null, analysed: "", target: "", name: "", saved: "", busy: "", error: "" };
// Keeps work while moving between pages. Keyed by user, so another sign-in never sees it.
// A running request writes here, so a page opened meanwhile still gets the result.
const drafts = new Map<string, Draft>();
const listeners = new Set<() => void>();
function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export function Workspace() {
  const userId = useAuth().session!.user.id;
  const draft = useSyncExternalStore(subscribe, () => drafts.get(userId) ?? empty);
  const [projects, setProjects] = useState<{ id: number; name: string }[]>([]);
  const { busy, error } = draft;

  function update(change: Partial<Draft>) {
    drafts.set(userId, { ...(drafts.get(userId) ?? empty), ...change });
    listeners.forEach((listener) => listener());
  }

  useEffect(() => {
    api<{ id: number; name: string }[]>("/api/projects").then(setProjects, (e: Error) => update({ error: e.message }));
  }, []);

  async function run(label: string, action: () => Promise<void>) {
    update({ busy: label, error: "" });
    try {
      await action();
    } catch (e) {
      update({ error: (e as Error).message });
    }
    update({ busy: "" });
  }

  const analyse = () => run("Analysing the request…", async () => {
    const text = draft.text;
    update({ analysis: await api<Analysis>("/api/analyse", { text }), analysed: text, saved: "" });
  });

  const save = () => run("Saving…", async () => {
    let target = draft.target;
    if (!target) {
      const made = await api<{ id: number; name: string }>("/api/projects", { name: draft.name });
      target = String(made.id);
      setProjects((all) => [made, ...all]);
      update({ target }); // a retry reuses this project instead of creating another
    }
    const analysis = draft.analysis!;
    await api(`/api/projects/${target}/versions`, {
      analysis, request: draft.analysed, tasks: analysis.deliverables.map((t) => ({ done: false, ...t })),
    });
    update({ saved: target });
  });

  const a = draft.analysis;
  return (
    <>
      <h1>Workspace</h1>
      <label>Client request
        <textarea rows={8} maxLength={8000} value={draft.text} disabled={!!busy}
          onChange={(e) => update({ text: e.target.value })} placeholder="Paste the client's message" />
      </label>
      <button onClick={analyse} disabled={!!busy || !draft.text.trim()}>Analyse request</button>
      <p role="status">{busy}</p>
      <p role="alert">{error}</p>
      {a && (
        <>
          <h2>Overview</h2>
          <p>{a.project_overview}</p>
          <h2>Requirements</h2>
          <ul>{a.requirements.map((r) => <li key={r.id}>{r.description} <small>({r.status}, {r.category})</small></li>)}</ul>
          {a.clarification_questions.length > 0 && (
            <>
              <h2>Questions for the client</h2>
              <ul>{a.clarification_questions.map((q) => <li key={q.id}>{q.question}</li>)}</ul>
            </>
          )}
          <div className="row">
            <label>Save to{" "}
              <select value={draft.target} disabled={!!busy} onChange={(e) => update({ target: e.target.value, saved: "" })}>
                <option value="">New project</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
            </label>
            {!draft.target && (
              <input aria-label="Project name" placeholder="Project name" maxLength={100} value={draft.name}
                onChange={(e) => update({ name: e.target.value })} />
            )}
            <button onClick={save} disabled={!!busy || !!draft.saved || (!draft.target && !draft.name.trim())}>Save</button>
          </div>
          {draft.saved && <p>Saved. <Link to={`/requirements?project=${draft.saved}`}>Set priorities</Link></p>}
        </>
      )}
    </>
  );
}

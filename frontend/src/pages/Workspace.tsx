import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { api } from "../services/apiClient";
import type { Analysis } from "./common";

type Draft = { text: string; target: string; busy: string; error: string; saved: string; analysis: Analysis | null };
const empty: Draft = { text: "", target: "", busy: "", error: "", saved: "", analysis: null };
const EXAMPLES: Record<string, string> = {
  "Online store": "We need an online store where customers can browse products, pay online and track their orders.",
  "Booking app": "Our clinic wants an app where patients book, reschedule and get reminders for appointments.",
  "Portfolio site": "I need a simple, modern website to show my design work and collect enquiries.",
};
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

  const user = useAuth().session!.user;
  const who = String(user.user_metadata?.full_name ?? user.email?.split("@")[0] ?? "").split(" ")[0];
  const stage = draft.busy.startsWith("Analysing") ? 1 : draft.busy ? 2 : 0;

  return (
    <>
      <h1>Welcome, {who}</h1>
      <section className="hero-panel">
        <div>
          <h2 className="title">Paste a request. Get a clear brief.</h2>
          <p className="muted">BriefReady finds the requirements, gaps and questions to ask your client.</p>
          <div className="prompt">
            <textarea aria-label="Client request" rows={3} maxLength={8000} value={draft.text} disabled={!!draft.busy}
              onChange={(e) => update({ text: e.target.value, analysis: null })} placeholder="Describe what your client is asking for…" />
            <div className="row">
              <select aria-label="Save to" value={draft.target} disabled={!!draft.busy} onChange={(e) => update({ target: e.target.value })}>
                <option value="">New project</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
              <button onClick={() => void submit()} disabled={!!draft.busy || !draft.text.trim()}>
                {draft.analysis ? "Retry save" : "✦ Analyse request"}
              </button>
            </div>
          </div>
          <p role="alert">{draft.error}</p>
          {draft.saved && <p>Saved. <Link to={`/project?project=${draft.saved}`}>Open project</Link></p>}
        </div>
        <div className="card progress-card">
          <h2 role="status">{draft.busy || "How it works"}</h2>
          <ol>{["Paste the client's message", "AI reads and checks it", "Saved as a project"].map((text, i) => (
            <li key={text} className={draft.busy && i === stage ? "now loading" : ""}>{text}</li>
          ))}</ol>
        </div>
      </section>

      <div className="chips">
        <span className="muted">Try an example:</span>
        {Object.entries(EXAMPLES).map(([label, text]) => (
          <button key={label} className="ghost" disabled={!!draft.busy} onClick={() => update({ text, analysis: null })}>{label}</button>
        ))}
      </div>

      <h2 className="title">Everything you need to scope smarter</h2>
      <div className="grid">
        {[["/projects", "Your projects", "Search, filter and reopen saved briefs."],
          ["/dashboard", "Dashboard", "Status, priorities and scope stability at a glance."],
          ["/clarification-studio", "Clarify", "Turn gaps into questions and record the answers."]].map(([to, title, text]) => (
          <Link key={to} to={to} className="card feature"><h2>{title}</h2><p className="muted">{text}</p></Link>
        ))}
      </div>
    </>
  );
}

import { useEffect, useState } from "react";
import { api } from "../services/apiClient";
import { ProjectPage, type Ctx } from "./common";

type Details = { status: string; data: { description?: string; done?: string[] } };

function Overview({ id, analysis, versions, busy, run }: Ctx) {
  const [details, setDetails] = useState<Details | null>(null);
  const [description, setDescription] = useState("");
  useEffect(() => {
    void run(async () => {
      const d = await api<Details>(`/api/projects/${id}`);
      setDetails(d);
      setDescription(d.data.description ?? "");
    });
  }, [id]);
  if (!details) return <p role="status">Loading…</p>;
  const done = details.data.done ?? [];
  const patch = (change: { status?: string; description?: string; done?: string[] }) => run(async () => {
    await api(`/api/projects/${id}`, change, "PATCH");
    setDetails(await api<Details>(`/api/projects/${id}`));
  }, "Saved.");
  return (
    <>
      <p>{analysis.project_overview}</p>
      <label>Status{" "}
        <select value={details.status} disabled={busy} onChange={(e) => void patch({ status: e.target.value })}>
          {["Draft", "Under Review", "Approved", "Completed"].map((s) => <option key={s}>{s}</option>)}
        </select>
      </label>
      <label>Description
        <textarea rows={3} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <button disabled={busy} onClick={() => void patch({ description })}>Save description</button>
      <h2>Deliverables</h2>
      <ul className="list">{analysis.deliverables.map((t, i) => (
        <li key={i}><label>
          <input type="checkbox" disabled={busy} checked={done.includes(t.title)}
            onChange={(e) => void patch({ done: e.target.checked ? [...done, t.title] : done.filter((x) => x !== t.title) })} />{" "}
          {t.title}
        </label></li>
      ))}</ul>
      <h2>Version history</h2>
      <ul>{[...versions].reverse().map((v) => (
        <li key={v.id}>Version {v.version_number}, {new Date(v.created_at).toLocaleString()} {v.change_summary}</li>
      ))}</ul>
    </>
  );
}

type Decision = { id: string; kind: string; requirement_id: string; reason: string };
type Change = { id: string; description: string };

function Client({ id, analysis, version, busy, run }: Ctx) {
  const [decisions, setDecisions] = useState<Decision[]>([]);
  const [changes, setChanges] = useState<Change[]>([]);
  const [change, setChange] = useState("");
  const base = `/api/projects/${id}`;
  const load = async () => {
    setDecisions(await api<Decision[]>(`${base}/decisions`));
    setChanges(await api<Change[]>(`${base}/change-requests`));
  };
  useEffect(() => void run(load), [id]);
  const decide = (kind: string, requirement_id: string) => run(async () => {
    await api(`${base}/decisions`, { kind, requirement_id });
    await load();
  }, "Recorded.");
  return (
    <>
      <ul className="list">{analysis.requirements.map((r) => (
        <li key={r.id}>
          <p><strong>{r.id}</strong> {r.description}</p>
          <small>Client's words: {r.quote || "no direct quote"}</small>
          <div className="row">
            <button disabled={busy} onClick={() => void decide("approved", r.id)}>Approve</button>
            <button disabled={busy} onClick={() => void decide("rejected", r.id)}>Reject</button>
            <span>{decisions.filter((d) => d.requirement_id === r.id).at(-1)?.kind ?? "Not reviewed"}</span>
          </div>
        </li>
      ))}</ul>
      <button disabled={busy} onClick={() => {
        if (window.confirm(`Freeze version ${version.version_number} as the agreed scope?`))
          void run(() => api(`${base}/freeze`, { version_id: version.id }), "Scope frozen.");
      }}>Freeze this scope</button>
      <h2>Change requests</h2>
      <div className="row">
        <input aria-label="Change request" placeholder="Describe the change" maxLength={2000} value={change}
          onChange={(e) => setChange(e.target.value)} />
        <button disabled={busy || !change.trim()} onClick={() => void run(async () => {
          await api(`${base}/change-requests`, { frozen_version_id: version.id, description: change });
          setChange("");
          await load();
        }, "Added.")}>Add</button>
      </div>
      <ul>{changes.map((c) => <li key={c.id}>{c.description}</li>)}</ul>
    </>
  );
}

export const Project = () => <ProjectPage title="Project">{(ctx) => <Overview {...ctx} />}</ProjectPage>;
export const Review = () => <ProjectPage title="Review">{(ctx) => <Client {...ctx} />}</ProjectPage>;

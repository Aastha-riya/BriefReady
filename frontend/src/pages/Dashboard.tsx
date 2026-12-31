import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Bars, Donut, Trend } from "../components/Charts";
import { api } from "../services/apiClient";
import type { Analysis, Version } from "./common";

type Stability = { percent: number; added: string[]; removed: string[]; modified: string[] };

export function Dashboard() {
  const project = useSearchParams()[0].get("project");
  return project ? <Board key={project} project={project} /> : <p role="status">Loading…</p>;
}

function Board({ project }: { project: string }) {
  const [versions, setVersions] = useState<Version[] | null>(null);
  const [history, setHistory] = useState<(Stability & { label: string })[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    async function load() {
      const all = (await api<Version[]>(`/api/projects/${project}/versions`)).sort((a, b) => a.version_number - b.version_number);
      setVersions(all);
      const recent = all.slice(-7);
      const reqs = (v: Version) => (JSON.parse(v.analysis_json) as Analysis).requirements;
      setHistory(await Promise.all(recent.slice(1).map(async (v, i) => ({
        label: `v${v.version_number}`,
        ...(await api<Stability>("/api/scope-stability", { previous: reqs(recent[i]), latest: reqs(v) })),
      }))));
    }
    load().catch((e: Error) => setError(e.message));
  }, [project]);

  if (error) return <p role="alert">{error}</p>;
  if (!versions) return <p role="status">Loading…</p>;
  const latest = versions.at(-1);
  if (!latest) return <p className="card">No analysis yet. <Link to="/">Analyse a request</Link>.</p>;
  const a = JSON.parse(latest.analysis_json) as Analysis;
  const status = (s: string) => a.requirements.filter((r) => r.status === s).length;
  const moscow = (m: string | null) => a.requirements.filter((r) => ((r as { moscow?: string | null }).moscow ?? null) === m).length;
  const last = history.at(-1);
  const q = `?project=${project}`;
  const kpis = [
    ["Requirements", a.requirements.length, "/requirements"],
    ["Open questions", a.clarification_questions.length, "/clarification-studio"],
    ["Scope risks", a.scope_risks.length, "/intelligence"],
    ["Scope stability", last ? `${last.percent.toFixed(1)}%` : "–", "/project"],
  ] as const;

  return (
    <>
      <div className="grid kpis">{kpis.map(([label, value, to]) => (
        <Link className="card" key={label} to={to + q}><small>{label}</small><b>{value}</b></Link>
      ))}</div>
      <div className="grid">
        <section className="card"><h2>Requirement status</h2>
          <Donut items={["CONFIRMED", "UNCLEAR", "MISSING", "EXCLUDED"].map((s) => ({ label: s[0] + s.slice(1).toLowerCase(), value: status(s) }))} />
        </section>
        <section className="card"><h2>MoSCoW priorities</h2>
          <Bars items={[...["Must", "Should", "Could", "Won't"].map((m) => ({ label: m, value: moscow(m) })), { label: "Not set", value: moscow(null) }]} />
        </section>
        <section className="card"><h2>Scope Stability</h2>
          {last ? (
            <>
              <Trend points={history.map((h) => ({ label: h.label, value: Math.round(h.percent * 10) / 10 }))} />
              <small>Latest change: {last.added.length} added, {last.removed.length} removed, {last.modified.length} modified</small>
            </>
          ) : <p>Appears after a second version.</p>}
        </section>
        <section className="card"><h2>Findings</h2>
          <Bars items={[{ label: "Unclear wording", value: a.ambiguities.length }, { label: "Risks", value: a.scope_risks.length },
            { label: "Contradictions", value: a.contradictions.length }, { label: "Deliverables", value: a.deliverables.length }]} />
        </section>
      </div>
    </>
  );
}

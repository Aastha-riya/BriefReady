import { useState } from "react";
import { api } from "../services/apiClient";
import { ProjectPage, type Ctx } from "./common";

const List = ({ title, items }: { title: string; items: string[] }) => (
  <>
    <h2>{title}</h2>
    {items.length ? <ul>{items.map((t, i) => <li key={i}>{t}</li>)}</ul> : <p>None found.</p>}
  </>
);

export const Intelligence = () => (
  <ProjectPage title="Intelligence">{({ analysis: a }) => (
    <>
      <List title="Unclear wording" items={a.ambiguities.map((x) => `“${x.phrase}” (${x.priority}): ${x.explanation} Ask: ${x.question}`)} />
      <List title="Scope risks" items={a.scope_risks.map((x) => `${x.title}: ${x.explanation} Impact: ${x.impact}`)} />
      <List title="Contradictions" items={a.contradictions.map((x) => `“${x.statement_a}” vs “${x.statement_b}”: ${x.explanation}`)} />
      <List title="Dependencies" items={a.dependencies.map((x) => `${x.source} → ${x.target}`)} />
    </>
  )}</ProjectPage>
);

export const Evidence = () => (
  <ProjectPage title="Evidence">{({ analysis: a, busy, run, save }) => (
    <>
      <ul className="list">{a.requirements.map((r) => (
        <li key={r.id}>
          <p><strong>{r.id}</strong> {r.description}</p>
          {r.quote ? <blockquote>{r.quote}</blockquote> : <p><small>No direct quote. Treat as an AI assumption.</small></p>}
          {!r.quote && r.status !== "EXCLUDED" && (
            <button disabled={busy} onClick={() => void run(async () =>
              save(await api("/api/evidence/dismiss", { analysis: a, requirement_id: r.id }), `Dismissed claim ${r.id}`), "Saved.")}>
              Dismiss claim
            </button>
          )}
        </li>
      ))}</ul>
      <List title="Traceability" items={a.rtm.map((x) => `${x.statement} → ${x.requirement_ids.join(", ") || "not covered"}`)} />
    </>
  )}</ProjectPage>
);

function Questions({ analysis: a, busy, run, save }: Ctx) {
  const [answers, setAnswers] = useState<Record<string, [string, string]>>({});
  const set = (id: string, outcome: string, text: string) => setAnswers((all) => ({ ...all, [id]: [outcome, text] }));
  if (!a.clarification_questions.length) return <p>No open questions.</p>;
  return (
    <>
      {a.clarification_questions.map((q) => {
        const [outcome, text] = answers[q.id] ?? ["unsure", ""];
        return (
          <div key={q.id}>
            <p><strong>{q.question}</strong><br /><small>{q.reason}</small></p>
            <div className="row">
              <select aria-label={`Outcome ${q.id}`} value={outcome} onChange={(e) => set(q.id, e.target.value, text)}>
                <option value="unsure">Still open</option><option value="yes">Yes</option><option value="no">No</option>
              </select>
              <input aria-label={`Answer ${q.id}`} placeholder="Client's answer" value={text} maxLength={2000}
                onChange={(e) => set(q.id, outcome, e.target.value)} />
            </div>
          </div>
        );
      })}
      <button disabled={busy || !Object.values(answers).some(([o]) => o !== "unsure")} onClick={() => void run(async () => {
        await save(await api("/api/apply-answers", { analysis: a, answers }), "Clarification answers applied");
        setAnswers({});
      }, "Saved as a new version.")}>Apply answers</button>
    </>
  );
}

export const Clarification = () => (
  <ProjectPage title="Clarification Studio">{(ctx) => <Questions {...ctx} />}</ProjectPage>
);

import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { Donut } from "../components/Charts";
import { getPref, setPref } from "../prefs";
import { api } from "../services/apiClient";
import { supabase } from "../services/supabase";
import { useAction } from "./common";

type Me = { full_name: string; org_name: string | null; data: Record<string, string> };
type Project = { id: number; name: string; status: string; updated_at: string };
const FIELDS = { display_name: "Display name", job_title: "Job title", department: "Team or department", industry: "Industry" };
const AREAS = { bio: "Short bio", workspace: "Workspace description" };
const STATUSES = ["Draft", "Under Review", "Approved", "Completed"];
const date = (value: string) => new Date(value).toLocaleDateString();

export function Profile() {
  const user = useAuth().session!.user;
  const [me, setMe] = useState<Me | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const { busy, message, run } = useAction();
  useEffect(() => {
    let active = true; // a late response must never overwrite what is being typed
    void run(async () => {
      const [profile, list] = await Promise.all([api<Me>("/api/profile"), api<Project[]>("/api/projects")]);
      if (active) { setMe(profile); setProjects(list); }
    });
    return () => { active = false; };
  }, []);
  if (!me) return <><h1>Profile</h1><p role="alert">{message}</p></>;

  const filled = [me.full_name, me.org_name, ...Object.keys({ ...FIELDS, ...AREAS }).map((k) => me.data[k])];
  const complete = Math.round((filled.filter(Boolean).length / filled.length) * 100);
  const recent = [...projects].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 5);
  const set = (key: string, value: string) => setMe({ ...me, data: { ...me.data, [key]: value } });
  function submit(event: FormEvent) {
    event.preventDefault();
    const { full_name, org_name, data } = me!;
    void run(async () => setMe(await api<Me>("/api/profile", { full_name: full_name || null, org_name, data }, "PATCH")), "Saved.");
  }

  return (
    <>
      <section className="card hero">
        <div className="avatar">{(me.full_name || user.email || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase()}</div>
        <div>
          <h1>{me.full_name || "Your profile"}</h1>
          <small>{[me.data.job_title, me.org_name, user.email].filter(Boolean).join(" · ")}<br />Member since {date(user.created_at)}</small>
        </div>
        <div className="meter"><small>Profile {complete}% complete</small><progress max={100} value={complete} /></div>
      </section>
      <div className="grid">
        <section className="card"><h2>Projects by status</h2>
          <Donut items={STATUSES.map((s) => ({ label: s, value: projects.filter((p) => p.status === s).length }))} />
        </section>
        <section className="card"><h2>Recent activity</h2>
          {recent.length ? <ul className="list">{recent.map((p) => <li key={p.id}>{p.name} <small>{date(p.updated_at)}</small></li>)}</ul> : <p>No projects yet.</p>}
        </section>
      </div>
      <form className="card form" onSubmit={submit}>
        <h2>Details</h2>
        <label>Full name<input required maxLength={150} value={me.full_name} onChange={(e) => setMe({ ...me, full_name: e.target.value })} /></label>
        <label>Organisation<input maxLength={500} value={me.org_name ?? ""} onChange={(e) => setMe({ ...me, org_name: e.target.value })} /></label>
        {Object.entries(FIELDS).map(([k, label]) => <label key={k}>{label}<input maxLength={500} value={me.data[k] ?? ""} onChange={(e) => set(k, e.target.value)} /></label>)}
        {Object.entries(AREAS).map(([k, label]) => <label key={k} className="wide">{label}<textarea rows={3} maxLength={500} value={me.data[k] ?? ""} onChange={(e) => set(k, e.target.value)} /></label>)}
        <button disabled={busy}>Save profile</button>
        <p role="alert">{message}</p>
      </form>
    </>
  );
}

export function Settings() {
  const user = useAuth().session!.user;
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [theme, setTheme] = useState(getPref("theme", "dark"));
  const [start, setStart] = useState(getPref("start", "/"));
  const [filter, setFilter] = useState(getPref("filter", "All"));
  const { busy, message, run } = useAction();
  const choose = (key: string, value: string, set: (v: string) => void) => { setPref(key, value); set(value); };

  function changePassword(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      if (password !== again) throw new Error("The passwords do not match.");
      const { error } = await supabase!.auth.updateUser({ password });
      if (error) throw error;
      setPassword("");
      setAgain("");
    }, "Password changed.");
  }

  const exportData = () => run(async () => {
    const projects = await api<Project[]>("/api/projects");
    const full = [];
    for (const p of projects) full.push({ ...p, versions: await api(`/api/projects/${p.id}/versions`) });
    const url = URL.createObjectURL(new Blob([JSON.stringify(full, null, 2)], { type: "application/json" }));
    Object.assign(document.createElement("a"), { href: url, download: "briefready-export.json" }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }, "Export downloaded.");

  const select = (label: string, value: string, options: string[][], onChange: (v: string) => void) => (
    <label>{label}<select value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
    </select></label>
  );

  return (
    <>
      <h1>Settings</h1>
      <p role="alert">{message}</p>
      <div className="grid">
        <section className="card stack"><h2>Appearance and preferences</h2>
          {select("Theme", theme, [["dark", "Dark"], ["light", "Light"]], (v) => choose("theme", v, setTheme))}
          {select("Page to open first", start, [["/", "New analysis"], ["/dashboard", "Dashboard"], ["/projects", "Projects"]], (v) => choose("start", v, setStart))}
          {select("Default project filter", filter, ["All", ...STATUSES].map((s) => [s, s]), (v) => choose("filter", v, setFilter))}
          <small>Saved on this device.</small>
        </section>
        <section className="card stack"><h2>Account</h2>
          <p>{user.email}<br /><small>Sign-in: {(user.app_metadata?.providers ?? ["email"]).join(", ")}<br />
            Member since {date(user.created_at)}<br />Last sign-in {date(user.last_sign_in_at ?? user.created_at)}</small></p>
          <button className="ghost" onClick={() => void supabase!.auth.signOut({ scope: "global" })}>Sign out on all devices</button>
        </section>
        <form className="card stack" onSubmit={changePassword}><h2>Password</h2>
          <label>New password<input type="password" autoComplete="new-password" minLength={8} required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
          <label>Repeat password<input type="password" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} /></label>
          <button disabled={busy}>Change password</button>
        </form>
        <section className="card stack"><h2>Your data</h2>
          <button className="ghost" disabled={busy} onClick={() => void exportData()}>Export projects (JSON)</button>
          <button className="ghost" disabled={busy} onClick={() => {
            if (window.confirm("Clear the general IRIS conversation?"))
              void run(() => api("/api/iris/history", undefined, "DELETE"), "Conversation cleared.");
          }}>Clear general IRIS chat</button>
        </section>
      </div>
    </>
  );
}

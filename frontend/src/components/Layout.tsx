import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { api } from "../services/apiClient";
import { getPref } from "../prefs";
import { supabase } from "../services/supabase";
import { Iris } from "./Iris";

const STEPS = [["/project", "Summary"], ["/requirements", "Requirements"], ["/intelligence", "Insights"],
  ["/evidence", "Evidence"], ["/clarification-studio", "Clarify"], ["/specification", "Specification"], ["/review", "Review"]];
let started = false; // the start page applies once per page load
type Project = { id: number; name: string; status: string };

export function Layout() {
  const { session } = useAuth();
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState("");
  const [loadedFor, setLoadedFor] = useState("");
  const key = `briefready:project:${session!.user.id}`;
  useEffect(() => {
    api<Project[]>("/api/projects").then((p) => { setProjects(p); setLoadedFor(pathname); setError(""); }, (e: Error) => setError(e.message));
  }, [pathname]);

  const wanted = params.get("project") ?? localStorage.getItem(key);
  const current = projects?.find((p) => String(p.id) === wanted) 
    // Fall back only once the list is fresh: a just-created project may not be in the old one.
    ?? (loadedFor === pathname ? projects?.[0] : undefined);
  const step = STEPS.some(([path]) => path === pathname);
  const inProject = step || pathname === "/dashboard";
  // Keeps the URL and every tab on the same project.
  useEffect(() => {
    if (!current) return;
    localStorage.setItem(key, String(current.id));
    if (inProject && params.get("project") !== String(current.id)) setParams({ project: String(current.id) }, { replace: true });
  }, [current, inProject, params, setParams, key]);
  useEffect(() => {
    if (started) return;
    started = true;
    if (pathname === "/" && getPref("start", "/") !== "/") navigate(getPref("start"), { replace: true });
  }, []);
  const q = current ? `?project=${current.id}` : "";

  return (
    <div className="shell">
      <aside>
        <div className="brand"><span>B</span>BriefReady</div>
        <form className="search" role="search" onSubmit={(e) => {
          e.preventDefault();
          navigate(`/projects?q=${encodeURIComponent(String(new FormData(e.currentTarget).get("q")))}`);
          e.currentTarget.reset();
        }}>
          <input name="q" aria-label="Search all projects" placeholder="Search your projects…" />
          <button>Search</button>
        </form>
        <nav>
          <NavLink to="/" end>Home</NavLink>
          <NavLink to={"/dashboard" + q}>Dashboard</NavLink>
          <NavLink to="/projects">Projects</NavLink>
          <NavLink to={"/project" + q} className={step ? "active" : ""}>Current project</NavLink>
          <NavLink to="/profile">Profile</NavLink>
          <NavLink to="/settings">Settings</NavLink>
        </nav>
        <footer>
          <small>{session?.user.email}</small>
          <button className="ghost" onClick={() => supabase?.auth.signOut({ scope: "local" })}>Sign out</button>
        </footer>
      </aside>
      <main>
        {error && <p role="alert">{error}</p>}
        {inProject && current && (
          <header>
            <select aria-label="Project" value={current.id}
              onChange={(e) => navigate(`${pathname}?project=${e.target.value}`)}>
              {projects!.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <span className="badge">{current.status}</span>
          </header>
        )}
        {step && current && <nav className="steps">{STEPS.map(([path, label]) => <NavLink key={path} to={path + q}>{label}</NavLink>)}</nav>}
        {inProject && projects?.length === 0 ? <p className="card">No projects yet. <NavLink to="/">Analyse your first request</NavLink>.</p> : <Outlet />}
      </main>
      <Iris />
    </div>
  );
}

import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { Iris } from "./Iris";
import { pages } from "../pages";
import { api } from "../services/apiClient";
import { supabase } from "../services/supabase";

export function Layout() {
  const { session } = useAuth();
  const [apiState, setApiState] = useState("checking");
  useEffect(() => {
    // A protected request, so "connected" means the API accepted this sign-in.
    api("/api/profile").then(() => setApiState("connected"), (e: Error) => setApiState(e.message));
  }, []);
  return (
    <div className="layout">
      <aside>
        <div className="brand">
          <b>◆</b> BriefReady<small>Turn client requests into clear project briefs</small>
        </div>
        <nav>
          {pages.map((p) => (
            <NavLink key={p.path} to={p.path} end>{p.title}</NavLink>
          ))}
        </nav>
        <p role="status">API: {apiState}</p>
        <p>{session?.user.email}</p>
        <button onClick={() => supabase?.auth.signOut({ scope: "local" })}>Sign out</button>
      </aside>
      <main>
        <Outlet />
      </main>
      <Iris />
    </div>
  );
}

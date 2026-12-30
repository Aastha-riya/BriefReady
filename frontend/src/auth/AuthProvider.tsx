import type { Session } from "@supabase/supabase-js";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { setTokenProvider } from "../services/apiClient";
import { supabase } from "../services/supabase";

// getSession refreshes an expired token before returning it.
setTokenProvider(async () => (await supabase?.auth.getSession())?.data.session?.access_token ?? null);

const AuthContext = createContext<{ session: Session | null; loading: boolean }>({ session: null, loading: true });
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState({ session: null as Session | null, loading: supabase !== null });
  useEffect(() => {
    if (!supabase) return;
    // Fires once with the stored session, then on sign-in, refresh and sign-out.
    const { data } = supabase.auth.onAuthStateChange((_event, session) => setState({ session, loading: false }));
    return () => data.subscription.unsubscribe();
  }, []);
  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>;
}

export function RequireAuth() {
  const { session, loading } = useAuth();
  const location = useLocation();
  if (loading) return <p role="status">Loading…</p>;
  return session ? <Outlet /> : <Navigate to="/sign-in" replace state={{ from: location.pathname }} />;
}

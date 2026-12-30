import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "../auth/AuthProvider";
import { supabase } from "../services/supabase";

export function SignIn() {
  const { session, loading } = useAuth();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(
    new URLSearchParams(window.location.search).get("error_description") ?? "",
  );

  if (!supabase)
    return <p className="auth">Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY in frontend/.env.local, then restart.</p>;
  if (loading) return <p className="auth" role="status">Loading…</p>;
  if (session) return <Navigate to={from} replace />;
  const auth = supabase.auth;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    const { data, error } = creating
      ? await auth.signUp({ email, password, options: { data: { full_name: name }, emailRedirectTo: window.location.origin } })
      : await auth.signInWithPassword({ email, password });
    setBusy(false);
    if (error) setMessage(error.message);
    else if (!data.session) setMessage("Check your email to confirm your account.");
  }

  async function google() {
    const { error } = await auth.signInWithOAuth({ provider: "google", options: { redirectTo: window.location.origin } });
    if (error) setMessage(error.message);
  }

  return (
    <form className="auth" onSubmit={submit}>
      <h1>BriefReady</h1>
      <button type="button" onClick={google}>Continue with Google</button>
      {creating && (
        <label>Full name<input value={name} onChange={(e) => setName(e.target.value)} required autoComplete="name" /></label>
      )}
      <label>Email<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" /></label>
      <label>
        Password
        <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required
          minLength={creating ? 8 : undefined} autoComplete={creating ? "new-password" : "current-password"} />
      </label>
      <button disabled={busy}>{creating ? "Create account" : "Sign in"}</button>
      <button type="button" className="link" onClick={() => { setCreating(!creating); setMessage(""); }}>
        {creating ? "I already have an account" : "Create an account"}
      </button>
      <p role="alert">{message}</p>
    </form>
  );
}

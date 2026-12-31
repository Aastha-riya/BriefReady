import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthProvider";
import { api } from "../services/apiClient";
import { supabase } from "../services/supabase";
import { useAction } from "./common";

type Me = { full_name: string; org_name: string | null; data: Record<string, string> };
const FIELDS = { job_title: "Job title", department: "Team or department", industry: "Industry", bio: "Short bio" };

export function Profile() {
  const [me, setMe] = useState<Me | null>(null);
  const { busy, message, run } = useAction();
  useEffect(() => void run(async () => setMe(await api<Me>("/api/profile"))), []);
  function submit(event: FormEvent) {
    event.preventDefault();
    const { full_name, org_name, data } = me!;
    void run(async () => setMe(await api<Me>("/api/profile",
      { full_name: full_name || null, org_name, data }, "PATCH")), "Saved.");
  }
  return (
    <>
      <h1>Profile</h1>
      <p role="alert">{message}</p>
      {me && (
        <form className="auth" onSubmit={submit}>
          <label>Full name<input required value={me.full_name} maxLength={150} onChange={(e) => setMe({ ...me, full_name: e.target.value })} /></label>
          <label>Organisation<input value={me.org_name ?? ""} maxLength={500} onChange={(e) => setMe({ ...me, org_name: e.target.value })} /></label>
          {Object.entries(FIELDS).map(([key, label]) => (
            <label key={key}>{label}<input value={me.data[key] ?? ""} maxLength={500}
              onChange={(e) => setMe({ ...me, data: { ...me.data, [key]: e.target.value } })} /></label>
          ))}
          <button disabled={busy}>Save profile</button>
        </form>
      )}
    </>
  );
}

export function Settings() {
  const user = useAuth().session!.user;
  const [password, setPassword] = useState("");
  const { busy, message, run } = useAction();
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const { error } = await supabase!.auth.updateUser({ password });
      if (error) throw error;
      setPassword("");
    }, "Password changed.");
  }
  return (
    <>
      <h1>Settings</h1>
      <h2>Account</h2>
      <p>{user.email}<br /><small>Member since {new Date(user.created_at).toLocaleDateString()}</small></p>
      <h2>Change password</h2>
      <form className="auth" onSubmit={submit}>
        <label>New password<input type="password" autoComplete="new-password" minLength={8} required value={password}
          onChange={(e) => setPassword(e.target.value)} /></label>
        <button disabled={busy}>Change password</button>
        <p role="alert">{message}</p>
      </form>
    </>
  );
}

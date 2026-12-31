// Device preferences. Storage can be blocked, so every access is guarded.
export function getPref(key: string, fallback = "") {
  try { return localStorage.getItem("briefready:" + key) ?? fallback; } catch { return fallback; }
}
export function setPref(key: string, value: string) {
  try { localStorage.setItem("briefready:" + key, value); } catch { /* preference is just not kept */ }
  if (key === "theme") document.documentElement.dataset.theme = value;
}

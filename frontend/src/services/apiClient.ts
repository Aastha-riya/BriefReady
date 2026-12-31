const baseUrl = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

/** Supplies the access token. Supabase sets this in Phase 3. */
let getToken: () => Promise<string | null> = async () => null;
export function setTokenProvider(provider: typeof getToken) {
  getToken = provider;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  if (!baseUrl) throw new ApiError(0, "VITE_API_URL is not set.");
  const token = await getToken();
  const response = await fetch(baseUrl + path, {
    method,
    headers: {
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new ApiError(response.status, typeof detail === "string" ? detail : "The request failed.");
  }
  if (response.status === 204) return undefined as T;
  if (response.headers.get("content-type")?.includes("pdf")) return (await response.blob()) as T;
  return response.json() as Promise<T>;
}

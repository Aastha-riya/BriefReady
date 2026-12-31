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
  const send = () => fetch(baseUrl + path, {
    method,
    headers: {
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  // A sleeping server drops the first request. Only reads are safe to repeat.
  const response = await send()
    .catch(async (e) => {
      if (method !== "GET") throw e;
      await new Promise((resolve) => setTimeout(resolve, 5000));
      return send();
    })
    .catch(() => {
      throw new ApiError(0, "Can't reach the server. It may be waking up: wait a minute, then reload.");
    });
  if (!response.ok) {
    const detail = (await response.json().catch(() => null))?.detail;
    throw new ApiError(response.status, typeof detail === "string" ? detail : "The request failed.");
  }
  if (response.status === 204) return undefined as T;
  if (response.headers.get("content-type")?.includes("pdf")) return (await response.blob()) as T;
  return response.json() as Promise<T>;
}

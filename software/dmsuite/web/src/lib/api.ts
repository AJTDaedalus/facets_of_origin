// REST helper. The login token lives in localStorage; every call sends it as a bearer token.
const KEY = "dmsuite.token";

export function token(): string | null {
  return localStorage.getItem(KEY);
}
export function setToken(t: string | null): void {
  if (t) localStorage.setItem(KEY, t);
  else localStorage.removeItem(KEY);
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = any>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  const res = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) setToken(null);
    const detail = typeof data.detail === "string" ? data.detail : res.statusText;
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

// A file sent as the request body (T6.37): a map or a token's art. The server reads the bytes, not the name.
export async function upload<T = any>(path: string, file: Blob): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/octet-stream" };
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  const res = await fetch(path, { method: "POST", headers, body: file });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401) setToken(null);
    throw new ApiError(res.status, typeof data.detail === "string" ? data.detail : res.statusText);
  }
  return data as T;
}

export const AUTH_API_URL = (import.meta.env.VITE_AUTH_API_URL || "http://127.0.0.1:5001").replace(/\/$/, "");
export const ANALYTICS_API_URL = (import.meta.env.VITE_ANALYTICS_API_URL || "http://127.0.0.1:5002").replace(/\/$/, "");
export const HOOKS_API_URL = (import.meta.env.VITE_HOOKS_API_URL || "http://127.0.0.1:5003").replace(/\/$/, "");

export interface SessionInfo {
  token: string;
  role: "admin" | "demo";
  username: string;
}

const SESSION_KEY = "bfb_jwt_session";

export function getSession(): SessionInfo | null {
  try {
    const raw = localStorage.getItem(SESSION_KEY);
    return raw ? (JSON.parse(raw) as SessionInfo) : null;
  } catch {
    return null;
  }
}

export function setSession(s: SessionInfo | null): void {
  if (!s) localStorage.removeItem(SESSION_KEY);
  else localStorage.setItem(SESSION_KEY, JSON.stringify(s));
}

export async function apiFetch<T = unknown>(baseUrl: string, path: string, init: RequestInit = {}): Promise<T> {
  const s = getSession();
  const headers = new Headers(init.headers || {});
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (s?.token) {
    headers.set("Authorization", `Bearer ${s.token}`);
  }
  const resp = await fetch(`${baseUrl}${path}`, { ...init, headers });
  if (resp.status === 401) {
    setSession(null);
    window.location.href = "/login";
    throw new Error("Session expired");
  }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error((data as { error?: string; detail?: string }).error || (data as { detail?: string }).detail || `HTTP ${resp.status}`);
  }
  return data as T;
}

export function buildFilterQuery(filters: Record<string, string>): string {
  const qs = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => {
    if (v) qs.set(k, v);
  });
  const s = qs.toString();
  return s ? `?${s}` : "";
}

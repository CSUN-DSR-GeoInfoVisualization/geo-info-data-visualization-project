const API_URL = import.meta.env.VITE_API_URL as string;
// Edge cache (2026-12-03): on firescope.dev, GET requests go through Netlify's /api proxy (netlify.toml) so public data
// is served from Netlify's CDN; writes stay direct. A proxy error or its 26 s timeout falls back to Render directly.
const VIA_EDGE = typeof window !== "undefined" && window.location.hostname === "firescope.dev";
const EDGE_RETRY = new Set([502, 503, 504]);

function authHeaders(): Record<string, string> {
  const token = localStorage.getItem("token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

// In-flight GET dedup. When App.tsx + Dashboard mount in the same tick and both
// call /me, the second call piggybacks on the first promise instead of opening
// a second round-trip. Mutating verbs (POST/PUT/DELETE) and bodied requests
// always go through fresh.
const _inflight = new Map<string, Promise<Response>>();

// Short-lived GET response cache (2026-12-01, owner: page switches must be instant). A page that remounts
// within CACHE_MS reuses the last good response instead of a new round-trip. Keyed per session (token), only
// 2xx responses, and any mutating request clears it so edits are never shown stale. 45 s stays under the
// 60 s polls (evacuation zones), so polling still sees fresh data.
const CACHE_MS = 45_000;
const _cache = new Map<string, { expires: number; res: Response }>();

export async function apiFetch(path: string, options: RequestInit = {}): Promise<Response> {
  const method = (options.method || "GET").toUpperCase();
  const dedupable = method === "GET" && !options.body;
  // user-specific paths are keyed per session; public data is shared, so a login-screen prefetch still hits
  const userScoped = /^\/(me|overrides|admin|research\/what-if)/.test(path);
  const key = dedupable ? `GET ${path}${userScoped ? " " + (localStorage.getItem("token") || "") : ""}` : null;

  if (!dedupable) _cache.clear();
  if (key) {
    const hit = _cache.get(key);
    if (hit && Date.now() < hit.expires) return hit.res.clone();
    const pending = _inflight.get(key);
    if (pending) return pending.then((r) => r.clone());
  }

  // Snapshot whether the user actually had a token at request-time. The 401
  // auto-reload should ONLY fire on a real session expiry — without this,
  // guests (no token) get reloaded on every auth-gated 401 = refresh loop.
  const hadToken = !!localStorage.getItem("token");

  const init: RequestInit = {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(options.headers as Record<string, string> || {}),
    },
  };
  const direct = () => fetch(`${API_URL}${path}`, init);
  const exec = (dedupable && VIA_EDGE
    ? fetch(`/api${path}`, init).then((res) => (EDGE_RETRY.has(res.status) ? direct() : res), () => direct())
    : direct()
  ).then((res) => {
    if (res.status === 401 && hadToken) {
      localStorage.removeItem("token");
      clearPersonalStorage();
      window.location.reload();
    }
    return res;
  });

  if (key) {
    _inflight.set(key, exec);
    // Clear once settled so later callers re-fetch fresh data instead of
    // getting a stale shared response. Dedup window is exactly the round-trip.
    exec.then((r) => {
      if (!r.ok) return;
      let lifetime = CACHE_MS;
      if (path.startsWith("/ops/")) {
        const cc = r.headers.get("Cache-Control") || "";
        if (/\bno-(store|cache)\b/i.test(cc)) return;
        const seconds = cc.match(/\bmax-age=(\d+)/i);
        if (seconds) lifetime = Math.min(lifetime, (Number(seconds[1]) - Number(r.headers.get("Age"))) * 1000);
      }
      if (lifetime > 0) _cache.set(key, { expires: Date.now() + lifetime, res: r.clone() });
    }, () => {});
    exec.finally(() => {
      if (_inflight.get(key) === exec) _inflight.delete(key);
    });
    return exec.then((r) => r.clone());
  }

  return exec;
}

/** Remove this browser's stored personal data (saved locations and their last conditions) on sign-out or an
 *  expired session, so the next person on a shared device never sees them. */
export function clearPersonalStorage(): void {
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k && (k === "fs.dash.locations" || k.startsWith("fs.wx."))) localStorage.removeItem(k);
    }
  } catch { /* storage blocked */ }
  _cache.clear();
}

/** Warm the cache in the background (errors ignored: the page fetches normally if this failed). */
export function prefetch(path: string): void {
  apiFetch(path).then((r) => r.body?.cancel?.(), () => {});
}

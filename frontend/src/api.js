// Same-origin API client. Session is an httpOnly cookie; nothing patient-level is kept in browser storage.
export class ApiError extends Error {
  constructor(status, error) {
    super(error?.message || "Request failed");
    this.status = status;
    this.code = error?.code;
    this.action = error?.action;
    this.detail = error?.detail;
  }
}

export async function api(path, { method = "GET", body, params } = {}) {
  let url = path;
  if (params) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      (Array.isArray(v) ? v : [v]).forEach((x) => qs.append(k, x));
    });
    const s = qs.toString();
    if (s) url += (url.includes("?") ? "&" : "?") + s;
  }
  let res;
  try {
    res = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Requested-With": "costing" },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, { code: "NETWORK", message: "The application server could not be reached.", action: "Check your connection and retry." });
  }
  let json = null;
  try { json = await res.json(); } catch { /* non-JSON */ }
  if (res.status === 401 && !path.startsWith("/api/auth/login")) window.dispatchEvent(new Event("costing:unauthenticated"));
  if (!res.ok || !json?.ok) throw new ApiError(res.status, json?.error || { message: `Request failed (${res.status})` });
  return json.data;
}

export function download(filename) {
  const a = document.createElement("a");
  a.href = `/api/exports/download/${encodeURIComponent(filename)}`;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

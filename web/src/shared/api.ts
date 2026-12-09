/** fetch с разбором ошибок FastAPI ({detail}) — один хелпер на все три страницы. */
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function detail(d: unknown, status: number): string {
  if (d && typeof d === "object" && "detail" in d) {
    const v = (d as { detail: unknown }).detail;
    if (typeof v === "string") return v;
    if (Array.isArray(v)) return v.map((x) => (x && typeof x === "object" && "msg" in x ? String((x as { msg: string }).msg) : String(x))).join("; ");
  }
  return `Ошибка ${status}`;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const h: Record<string, string> = { ...(headers as Record<string, string>) };
  const tok = typeof localStorage !== "undefined" ? localStorage.getItem("kv_admin_token") : null;
  if (tok && path.startsWith("/api/admin")) h.Authorization = `Bearer ${tok}`;
  if (json !== undefined) h["Content-Type"] = "application/json";
  const r = await fetch(path, { ...rest, headers: h, body: json !== undefined ? JSON.stringify(json) : rest.body });
  const text = await r.text();
  let d: unknown = null;
  try { d = text ? JSON.parse(text) : null; } catch { d = text; }
  if (!r.ok) throw new ApiError(r.status, detail(d, r.status));
  return d as T;
}

export const post = <T = unknown>(path: string, json: unknown = {}) => api<T>(path, { method: "POST", json });

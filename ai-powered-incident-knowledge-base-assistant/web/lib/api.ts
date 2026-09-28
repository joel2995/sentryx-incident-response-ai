export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = unknown>(
  path: string,
  opts: { method?: "GET" | "POST" | "PATCH"; body?: unknown; params?: Record<string, string | number | boolean> } = {},
): Promise<T> {
  const qs = opts.params ? "?" + new URLSearchParams(Object.entries(opts.params).map(([k, v]) => [k, String(v)])) : "";
  const res = await fetch(`/api/proxy/${path.replace(/^\//, "")}${qs}`, {
    method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
    headers: { "Content-Type": "application/json" },
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    window.location.href = `/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`;
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown })?.detail;
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail ?? data).slice(0, 400));
  }
  return data as T;
}

export const CATEGORIES = ["Storage", "Application", "Security", "Performance", "Database", "Hardware", "Network",
  "Access Management", "Configuration", "Media Pipeline"];
export const PRIORITIES = ["P1", "P2", "P3", "P4"];
export const ENVIRONMENTS = ["Production", "Staging", "DR"];
export const REGIONS = ["Chennai-DC", "Bangalore-DC", "Mumbai-Cloud", "Singapore-Edge", "Frankfurt-Edge", "Virginia-Cloud"];

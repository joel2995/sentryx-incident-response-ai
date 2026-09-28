// Server-side proxy to the FastAPI service. Forwards the signed-in user's JWT from the httpOnly cookie;
// the backend enforces roles. Only whitelisted API paths are reachable.
import { NextRequest, NextResponse } from "next/server";
import { API_URL, SESSION_COOKIE } from "@/lib/session";

const ALLOWED = /^(ready|health|auth\/me|api\/v1\/.+|a2a\/.+|\.well-known\/agent\.json)$/;

async function forward(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const target = path.join("/");
  if (!ALLOWED.test(target)) {
    return NextResponse.json({ detail: "Path not allowed" }, { status: 404 });
  }
  const token = req.cookies.get(SESSION_COOKIE)?.value;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  try {
    const res = await fetch(`${API_URL}/${target}${req.nextUrl.search}`, {
      method: req.method,
      headers,
      body: ["GET", "HEAD"].includes(req.method) ? undefined : await req.text(),
      cache: "no-store",
    });
    return new NextResponse(await res.text(), {
      status: res.status,
      headers: { "Content-Type": res.headers.get("Content-Type") ?? "application/json" },
    });
  } catch {
    return NextResponse.json(
      { detail: `Cannot reach the API at ${API_URL}. Start it with: uvicorn app.main:app --port 8000` },
      { status: 502 },
    );
  }
}

export const GET = forward;
export const POST = forward;
export const PATCH = forward;

import { NextRequest, NextResponse } from "next/server";
import { COOKIE_NAME, SESSION_TTL_SECONDS, authConfig, createToken, safeEqual, sameOrigin, sha256Hex } from "@/lib/auth";

// In-memory limiter: 5 failures / 15 min per client, then 429. Resets on restart (fine for one admin).
const fails = new Map<string, { n: number; first: number }>();
const WINDOW_MS = 15 * 60 * 1000;
const MAX_FAILS = 5;

function clientKey(req: NextRequest): string {
  return req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || req.headers.get("x-real-ip") || "local";
}

export async function POST(req: NextRequest) {
  const cfg = authConfig();
  if (!cfg.ok) {
    return NextResponse.json(
      { error: "Server not configured: set ADMIN_USERNAME, ADMIN_PASSWORD (8+ chars) and SESSION_SECRET (32+ chars)." },
      { status: 500 },
    );
  }
  if (!sameOrigin(req)) return NextResponse.json({ error: "bad origin" }, { status: 403 });

  const key = clientKey(req);
  const now = Date.now();
  const rec = fails.get(key);
  if (rec && now - rec.first > WINDOW_MS) fails.delete(key);
  const cur = fails.get(key);
  if (cur && cur.n >= MAX_FAILS) {
    return NextResponse.json({ error: "Too many attempts. Try again in 15 minutes." }, { status: 429 });
  }

  let body: { username?: unknown; password?: unknown } = {};
  try {
    body = await req.json();
  } catch {
    /* fallthrough: treated as failure */
  }
  const u = typeof body.username === "string" ? body.username : "";
  const p = typeof body.password === "string" ? body.password : "";

  // Hash both sides so comparison time does not depend on where strings differ; check both fields always.
  const [uOk, pOk] = await Promise.all([
    sha256Hex(u).then(async (h) => safeEqual(h, await sha256Hex(cfg.username))),
    sha256Hex(p).then(async (h) => safeEqual(h, await sha256Hex(cfg.password))),
  ]);
  if (!(uOk && pOk)) {
    fails.set(key, { n: (cur?.n ?? 0) + 1, first: cur?.first ?? now });
    await new Promise((r) => setTimeout(r, 500));
    return NextResponse.json({ error: "Invalid username or password" }, { status: 401 });
  }

  fails.delete(key);
  const res = NextResponse.json({ ok: true });
  res.cookies.set(COOKIE_NAME, await createToken(), {
    httpOnly: true,
    sameSite: "strict",
    secure: process.env.COOKIE_SECURE === "true",
    path: "/",
    maxAge: SESSION_TTL_SECONDS,
  });
  return res;
}
